"""팀 DB에 넣는 한 줄의 모양과 저장 순서. 실제 DB에는 접속하지 않는다."""

import hashlib
import unittest
from types import SimpleNamespace
from uuid import UUID

from PIL import Image
from vision import db
from vision.pipeline import Result

USER = "d39bff2b-573b-4c97-b40d-aa66c08c6514"


def photos():
    return [Result(image=Image.new("RGB", (40, 40), color), ready=True, reason="ok", view=view)
            for color, view in (("red", "front"), ("blue", "back"))]


class FakeClient:
    """Supabase 클라이언트에서 쓰는 부분만. 부른 순서를 log 에 남긴다."""

    def __init__(self):
        self.log = []
        self.storage = SimpleNamespace(from_=lambda bucket: SimpleNamespace(
            upload=lambda **kw: self.log.append(("upload", bucket, kw["path"]))))

    def table(self, name):
        return SimpleNamespace(insert=lambda row: SimpleNamespace(
            execute=lambda: self.log.append(("insert", name, row))))


ATTRS = {"category": "top", "clothing_type": "티셔츠", "colors": ["빨강", "흰색"], "pattern": "무지",
         "sleeve_length": "반소매", "garment_length": "보통", "description": " 빨강 무지 반소매 티셔츠로 "}


class Record(unittest.TestCase):
    def test_same_name_gives_the_same_id_and_the_path_starts_with_the_owner(self):
        a = db.build_record(b"png", (40, 40), "top", "top-1", USER)
        b = db.build_record(b"png", (40, 40), "top", "top-1", USER)
        self.assertEqual(a["id"], b["id"])
        UUID(a["id"])
        self.assertTrue(a["image_path"].startswith(f"{USER}/{a['id']}/"))
        self.assertEqual(a["image_sha256"], hashlib.sha256(b"png").hexdigest())

    def test_analysis_fields_keep_the_table_words(self):
        fields = db.analysis_fields(ATTRS, "abc", "gpt-5.6")
        self.assertEqual(fields["description"], "빨강 무지 반소매 티셔츠로")
        self.assertEqual(fields["color"], "빨강, 흰색")
        self.assertEqual(fields["analysis_status"], "completed")
        self.assertEqual(fields["attributes"]["extracted_by"], "vision_model1")
        self.assertNotIn("description", fields["attributes"])
        self.assertNotIn("category", fields["attributes"])


class Register(unittest.TestCase):
    def test_photo_is_uploaded_before_the_row_and_the_front_is_used(self):
        client = FakeClient()
        row = db.register_garment(photos(), name="top-1", client=client, user_id=USER, category="top",
                                  attributes=ATTRS, model="gpt-5.6")
        self.assertEqual([entry[0] for entry in client.log], ["upload", "insert"])
        self.assertEqual(client.log[0][2], row["image_path"])
        self.assertEqual(row["description"], "빨강 무지 반소매 티셔츠로")
        front = db._to_png(photos()[0].image)
        self.assertEqual(row["image_sha256"], hashlib.sha256(front).hexdigest())

    def test_without_attributes_only_the_basic_columns_are_filled(self):
        client = FakeClient()
        row = db.register_garment(photos(), name="top-2", client=client, user_id=USER, category="top")
        self.assertNotIn("description", row)

    def test_no_category_means_nothing_is_written(self):
        client = FakeClient()
        with self.assertRaises(ValueError):
            db.register_garment(photos(), client=client, user_id=USER)
        self.assertEqual(client.log, [])


if __name__ == "__main__":
    unittest.main()
