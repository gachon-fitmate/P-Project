"""종류(상의/하의/외투)를 정하는 방법을 같은 사진으로 비교한다.

속성 추출은 그대로 두고 종류를 누가 정하느냐만 바꾼다. 등록에 쓰는 방법(config.CATEGORY_SOURCES)에
추가 학습 전의 분류 모델을 더해 비교한다.

    resnet_public   촬영 사진으로 이어서 학습하기 전의 분류 모델이 정한다 (weights/category_public.pt 가 있을 때만)
    resnet          분류 모델이 정하고, 그 종류로 고정해 LLM에 속성을 묻는다
    gemma           소형 모델이 정하고, 그 종류로 고정해 LLM에 속성을 묻는다
    gpt             속성을 추출하는 LLM이 종류까지 함께 정한다

정답은 폴더 이름에서 읽는다. server.py --save-raw 로 모은 원본을 그대로 쓰면 된다.

    data/raw/<옷ID>_<종류>/<방향>/*.jpg

    python compare.py                               # 모든 방법
    python compare.py --versions resnet gpt         # 일부만
    python compare.py --weights 다른폴더            # 다른 폴더의 분류 모델로
    python compare.py --src data/crops --cropped    # 이미 오려 둔 사진으로
    python compare.py --src data/crops --cropped --only 46-75 --weights out/person_split/mixed
                                                    # 학습에서 뺀 옷(vision.train --exclude)만
    python compare.py --src data/crops --cropped --only 46-75 --versions resnet_public resnet --no-llm
                                                    # 분류 모델끼리만 (LLM을 부르지 않아 비용이 없다)
    python compare.py --src data/raw --no-crop --only 46-57,59-75 --versions gpt
                                                    # 탐지·크롭 없이 원본 사진 그대로 (전처리 효과 비교)

방법별 종류 정확도, 걸린 시간, 토큰 수를 표로 출력하고 out/compare/<실행 시각>/ 에 남긴다.
Langfuse 키가 있으면 옷 한 벌 × 방법 하나를 기록 하나로 묶고, 맞혔는지를 점수로 붙인다.
"""

import argparse
import csv
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from vision import config, llm
from vision.crop import crop_garment
from vision.dataset import garment_number, load_image, parse_numbers, scan
from vision.detect import pick_ready
from vision.pipeline import Pipeline, Result, merge_category
from vision.session import search_area

# 분류 모델로 종류를 정하는 방법과 그 가중치 파일(weights/<이름>.pt).
# resnet_public 은 공개 데이터만으로 학습한 모델이다. 등록에는 쓰지 않고,
# 촬영 사진으로 이어서 학습한 효과를 보려고 비교에만 넣는다.
CLASSIFIERS = {"resnet_public": "category_public", "resnet": "category"}
VERSIONS = [*CLASSIFIERS, *(v for v in config.CATEGORY_SOURCES if v not in CLASSIFIERS)]
NAMES = {"resnet_public": "ResNet(추가 학습 전)", "resnet": "ResNet", "gemma": "Gemma", "gpt": "GPT"}
VIEW_MARKS = ("맞음", "모름", "틀림")
COLUMNS = ["garment", "truth", "version", "category", "correct", "clothing_type",
           "category_seconds", "total_seconds",
           "openai_input_tokens", "openai_output_tokens", "ollama_input_tokens", "ollama_output_tokens",
           "views", "views_result", "error"]


def category_by(version):
    """llm 모듈에 넘길 이름. 분류 모델은 어느 가중치를 쓰든 llm 쪽에서는 같은 방법이다."""
    return "resnet" if version in CLASSIFIERS else version


def label(version, backend):
    """표에 쓸 방법 이름. 종류를 정하는 쪽과 속성을 추출하는 쪽이 다르면 둘을 이어 쓴다.

    backend 가 None 이면 속성을 추출하지 않은 것이다 (--no-llm).
    """
    if backend is None:
        return NAMES[version]
    attrs_by = llm.category_source(backend)
    return NAMES[version] if version == attrs_by else f"{NAMES[version]} → {NAMES[attrs_by]}"


def capture(pipeline, path, view):
    """저장된 원본 한 장을 등록할 때와 같은 방법(안내선 주변에서 탐지 → 크롭)으로 오려 낸다.

    옷을 찾지 못하면 None.
    """
    img = load_image(path)
    area, guide, _, _ = search_area(img)
    det, ready, reason = pick_ready(pipeline.detector.detect(area), area.size, guide)
    if det is None:
        return None
    return Result(image=crop_garment(area, det), ready=ready, reason=reason, view=view, conf=det.conf)


def load_garments(src, pipeline=None, only=None):
    """옷마다 방향별로 한 장씩 골라 처리 결과로 만든다. [(옷 폴더 이름, 정답 종류, [Result])]

    pipeline 을 주면 원본 프레임으로 보고 오려 내고, 주지 않으면 이미 오려 둔 사진으로 보고 그대로 쓴다.
    한 방향에 여러 장이 있으면 가장 나중에 찍은 것을 쓴다. 옷을 찾지 못한 사진이 있는 옷은 뺀다.
    only(옷 번호 모음)를 주면 그 번호의 옷만 쓴다.
    """
    picked = {}
    for s in scan(src):
        if only is not None and garment_number(s.garment) not in only:
            continue
        # scan 은 파일 이름 순으로 돌려주고 파일 이름은 촬영 시각이라, 뒤에 온 것이 나중에 찍은 것이다
        picked.setdefault(s.garment, {"category": s.category, "views": {}})["views"][s.view] = s.path

    garments = []
    for name, item in picked.items():
        results = []
        for view in config.VIEWS:
            path = item["views"].get(view)
            if path is None:
                continue
            if pipeline is None:
                result = Result(image=load_image(path), ready=True, reason="ok", view=view)
            else:
                result = capture(pipeline, path, view)
            if result is None:
                print(f"[제외] {name}: {config.KOREAN[view]} 사진에서 옷을 찾지 못했습니다 ({path.name})")
                break
            if not result.ready:
                print(f"[확인] {name} {config.KOREAN[view]}: {result.reason}")
            results.append(result)
        else:
            garments.append((name, item["category"], results))
    return garments


@contextmanager
def span(name, **fields):
    """Langfuse에 구간 하나를 남긴다. 키가 없으면 아무것도 하지 않고 None 을 넘긴다."""
    if not llm.tracing_enabled():
        yield None
        return
    from langfuse import get_client

    with get_client().start_as_current_observation(name=name, as_type="span", **fields) as observation:
        yield observation


@contextmanager
def trace(run_id, version, garment, truth):
    """옷 한 벌 × 방법 하나를 Langfuse 기록 하나로 묶는다.

    방법 이름을 태그로, 실행 시각을 세션으로 붙인다. Langfuse 화면에서 방법별로 걸러 보거나
    한 번의 실행을 통째로 볼 수 있다. 안에서 부른 LLM 호출은 이 기록 아래에 들어간다.
    """
    if not llm.tracing_enabled():
        yield None
        return
    from langfuse import propagate_attributes

    with propagate_attributes(session_id=run_id, tags=["compare", version], trace_name=f"compare_{version}"):
        with span(f"compare_{version}", input={"garment": garment, "truth": truth}) as root:
            yield root


def view_result(results, seen):
    """LLM이 읽은 방향을 폴더의 방향과 비교한다. 하나라도 틀리면 틀림, 틀린 것 없이 모른다고 했으면 모름."""
    if not seen:
        return ""
    if any(s and s != r.view for r, s in zip(results, seen)):
        return "틀림"
    return "모름" if None in seen else "맞음"


def run_version(version, results, pipeline, backend, use_llm=True):
    """한 가지 방법으로 옷 한 벌을 분석하고 표 한 줄에 들어갈 값을 돌려준다.

    use_llm 이 아니면 분류 모델의 답만 보고 LLM은 부르지 않는다 (분류 모델 방법만 가능).
    """
    calls, seen = [], []
    started = time.perf_counter()
    category_seconds = None

    if version in CLASSIFIERS:
        # 등록할 때는 촬영 직후에 하는 일이다. 분류 모델은 LLM 호출이 아니라 Langfuse에 직접 적는다
        with span("resnet_category") as observation:
            classifier = pipeline.classifier(CLASSIFIERS[version])
            for r in results:
                _, r.category_scores = classifier.predict(r.image)
            category_seconds = time.perf_counter() - started
            if observation:
                observation.update(output={"category": merge_category(results),
                                           "scores": [r.category_scores for r in results]})
        if not use_llm:
            return {"category": merge_category(results), "category_seconds": category_seconds,
                    "total_seconds": category_seconds,
                    **{f"{name}_{key}": 0 for name in config.LLM_BACKENDS
                       for key in ("input_tokens", "output_tokens")}}

    # 등록할 때와 같은 질문을 보내려고 방향도 함께 묻는다. 답은 기록만 하고 사진 순서는 바꾸지 않는다
    on_views = (lambda views: seen.extend(views) or "ok") if config.LLM_CHECK_VIEWS else None
    attrs = llm.analyze_garment(results, backend, category_by(version), on_views, calls=calls)
    row = {"category": attrs["category"], "clothing_type": attrs.get("clothing_type", ""),
           "total_seconds": time.perf_counter() - started,
           # LLM이 종류를 정하는 방법에서는 첫 호출의 답이 돌아온 때가 종류가 정해진 때다
           "category_seconds": calls[0]["seconds"] if category_seconds is None else category_seconds,
           "views": "/".join(config.KOREAN[s] if s else "모름" for s in seen),
           "views_result": view_result(results, seen)}
    for name in config.LLM_BACKENDS:
        for key in ("input_tokens", "output_tokens"):
            row[f"{name}_{key}"] = sum(c[key] or 0 for c in calls if c["backend"] == name)
    return row


def summarize(rows, versions, backend):
    """방법별로 한 줄씩 요약한다. 실패한 호출은 정확도와 평균에서 빼고 따로 센다."""
    def mean(values):
        return sum(values) / len(values) if values else 0.0

    table = []
    for version in versions:
        done = [r for r in rows if r["version"] == version and not r["error"]]
        line = {"방법": label(version, backend),
                "종류 정확도": _ratio(done)}
        for category in config.CATEGORIES:
            line[config.KOREAN[category]] = _ratio([r for r in done if r["truth"] == category])
        line["종류 결정(초)"] = f"{mean([r['category_seconds'] for r in done]):.2f}"
        line["전체(초)"] = f"{mean([r['total_seconds'] for r in done]):.2f}"
        for name in config.LLM_BACKENDS:
            line[f"{NAMES[llm.category_source(name)]} 토큰(입력/출력)"] = "{:.0f}/{:.0f}".format(
                mean([r[f"{name}_input_tokens"] for r in done]), mean([r[f"{name}_output_tokens"] for r in done]))
        line["앞뒤(맞음/모름/틀림)"] = "/".join(str(sum(r["views_result"] == m for r in done)) for m in VIEW_MARKS)
        line["실패"] = str(sum(r["version"] == version and bool(r["error"]) for r in rows))
        table.append(line)
    return table


def _ratio(rows):
    """'맞힌 수/전체 (정확도)'. 해당하는 옷이 없으면 '-'."""
    if not rows:
        return "-"
    hit = sum(r["correct"] for r in rows)
    return f"{hit}/{len(rows)} ({hit / len(rows):.0%})"


def _width(text):
    """터미널에서 차지하는 칸 수. 한글은 두 칸이다."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def print_table(table):
    widths = {key: max(_width(key), *(_width(line[key]) for line in table)) for key in table[0]}
    for line in [dict(zip(table[0], table[0])), *table]:
        print("  ".join(line[key] + " " * (widths[key] - _width(line[key])) for key in widths))


def write_csv(path, rows, columns):
    # 엑셀에서 한글이 깨지지 않게 BOM을 붙인다
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description="종류를 정하는 방법 비교")
    p.add_argument("--src", default=str(config.RAW_DIR), help="<옷ID>_<종류>/<방향>/ 구조의 사진 폴더")
    p.add_argument("--cropped", action="store_true", help="이미 오려 둔 사진이다. 탐지와 크롭을 건너뛴다")
    p.add_argument("--no-crop", action="store_true",
                   help="원본 사진을 탐지·크롭 없이 그대로 넣는다. 전처리를 한 경우와 비교할 때 쓴다")
    p.add_argument("--versions", nargs="+", choices=VERSIONS, default=VERSIONS,
                   help="비교할 방법 (종류를 정하는 쪽)")
    p.add_argument("--llm-backend", choices=list(config.LLM_BACKENDS), default=config.LLM_BACKEND,
                   help="속성 추출에 쓸 LLM")
    p.add_argument("--weights", default=str(config.WEIGHT_DIR), help="분류 모델 가중치 폴더")
    p.add_argument("--out", default=str(config.ROOT / "out" / "compare"))
    p.add_argument("--only", default="",
                   help="이 번호의 옷만 비교한다. vision.train --exclude 로 학습에서 뺀 옷을 준다. 예) 46-75")
    p.add_argument("--no-llm", action="store_true",
                   help="분류 모델 방법(resnet_public, resnet)의 종류만 보고 LLM은 부르지 않는다")
    args = p.parse_args()

    pipeline = Pipeline(args.weights)
    pipelines = dict.fromkeys(VERSIONS, pipeline)
    if not (Path(args.weights) / f"{CLASSIFIERS['resnet_public']}.pt").exists():
        # 추가 학습 전 모델은 어느 폴더의 모델과 비교하든 같으므로, 없으면 weights/ 의 것을 쓴다
        pipelines["resnet_public"] = Pipeline(config.WEIGHT_DIR)
    # 가중치 파일이 없는 분류 모델은 비교에서 뺀다
    versions = [v for v in args.versions if v not in CLASSIFIERS or pipelines[v].has(CLASSIFIERS[v])]
    if args.no_llm:
        versions = [v for v in versions if v in CLASSIFIERS]

    only = parse_numbers(args.only) or None
    if only:
        print(f"옷 번호 {args.only} 만 비교합니다")
    # 이미 오려 둔 사진이든 일부러 자르지 않는 원본이든, 들어온 사진을 그대로 쓴다
    garments = load_garments(args.src, None if args.cropped or args.no_crop else pipeline, only)
    if not garments or not versions:
        raise SystemExit(f"비교할 사진이나 방법이 없습니다: {args.src}")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = Path(args.out) / stamp
    (out / "crops").mkdir(parents=True, exist_ok=True)
    for name, _, results in garments:
        # LLM과 분류 모델에 실제로 들어간 사진. 결과가 이상하면 여기부터 본다
        for r in results:
            r.image.save(out / "crops" / f"{name}_{r.view}.jpg", quality=95)

    # 첫 옷에서 모델과 라이브러리를 올리는 시간이 섞이지 않게 미리 불러 둔다
    for version in versions:
        if version in CLASSIFIERS:
            pipelines[version].classifier(CLASSIFIERS[version]).predict(garments[0][2][0].image)
    if not args.no_llm:
        llm.make_client(args.llm_backend)
        try:
            for version in versions:
                llm.warm_up(args.llm_backend, category_by(version))
        except OSError as e:
            raise SystemExit(f"소형 모델을 불러올 수 없습니다. Ollama가 켜져 있는지 확인하세요 ({e})")

    run_id = f"compare-{stamp}"
    shown = None if args.no_llm else args.llm_backend   # 표에 쓸 방법 이름을 정할 때만 쓴다
    rows = []
    for i, (name, truth, results) in enumerate(garments, start=1):
        print(f"[{i}/{len(garments)}] {name} (정답 {config.KOREAN[truth]}, 사진 {len(results)}장)")
        for version in versions:
            row = dict.fromkeys(COLUMNS, "")
            row.update(garment=name, truth=truth, version=version, correct=False)
            with trace(run_id, version, name, truth) as root:
                try:
                    row.update(run_version(version, results, pipelines[version], args.llm_backend,
                                           not args.no_llm))
                    row["correct"] = row["category"] == truth
                except Exception as e:   # 한 번의 호출 실패로 나머지 비교까지 멈추지 않게 한다
                    row["error"] = f"{type(e).__name__}: {e}"
                if root:
                    root.update(output={k: row[k] for k in ("category", "correct", "clothing_type", "error")})
                    if not row["error"]:
                        root.score_trace(name="category_correct", value=float(row["correct"]),
                                         data_type="BOOLEAN",
                                         comment=f"정답 {config.KOREAN[truth]}, 답 {config.KOREAN[row['category']]}")
            if row["error"]:
                print(f"    {label(version, shown)}: 실패 ({row['error']})")
            else:
                print("    {}: {} {}  종류 {:.2f}초 / 전체 {:.2f}초".format(
                    label(version, shown), config.KOREAN[row["category"]],
                    "O" if row["correct"] else "X", row["category_seconds"], row["total_seconds"]))
            rows.append(row)
    llm.flush()

    table = summarize(rows, versions, shown)
    print()
    print_table(table)
    write_csv(out / "results.csv", rows, COLUMNS)
    write_csv(out / "summary.csv", table, list(table[0]))
    print(f"\n저장: {out}")
    if llm.tracing_enabled():
        print(f"Langfuse 세션: {run_id}")


if __name__ == "__main__":
    main()
