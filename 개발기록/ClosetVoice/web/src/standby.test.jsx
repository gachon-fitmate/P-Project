import React from 'react';
import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, beforeEach, expect, test, vi} from 'vitest';
import {APP_IDLE, MIRROR_IDLE, Standby, useStandby} from './standby';

function Screen({phase = 'idle', busy = false}) {
  const standby = useStandby({phase, busy});
  return <><p>{standby.mode}</p><Standby mode={standby.mode} onWake={standby.wake} onOpen={standby.open}/></>;
}
let door;
const stop = vi.fn();
beforeEach(() => {
  vi.useFakeTimers();
  door = 'closed';
  globalThis.fetch = vi.fn(async () => ({ok: true, json: async () => ({door})}));
  Object.defineProperty(navigator, 'mediaDevices', {configurable: true, value: {getUserMedia: vi.fn(async () => ({getTracks: () => [{stop}]}))}});
});
afterEach(() => { cleanup(); vi.useRealTimers(); stop.mockClear(); });
const wait = async ms => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };

test('쉬는 화면은 터치하면 거울, 거울에서 옷장 열기를 누르면 앱이 되고 카메라를 놓는다', async () => {
  render(<Screen/>);
  expect(screen.getByText('rest')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '화면 켜기'}));
  expect(screen.getByText('mirror')).toBeTruthy();
  await wait(0);
  expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', {name: '옷장 열기'}));
  expect(screen.getByText('app')).toBeTruthy();
  expect(stop).toHaveBeenCalled();
});

test('호출어를 들으면 거울을 건너뛰고 바로 앱이 된다', () => {
  const {rerender} = render(<Screen/>);
  rerender(<Screen phase="listening"/>);
  expect(screen.getByText('app')).toBeTruthy();
});

test('"헤이 핏메이트, 하의 보여줘"처럼 이어 말해 바로 처리 단계로 가도 앱이 된다', () => {
  const {rerender} = render(<Screen/>);
  rerender(<Screen phase="busy"/>);
  expect(screen.getByText('app')).toBeTruthy();
});

test('페이지를 열며 마이크를 켜는 동안에는 쉬는 화면 그대로다', () => {
  const {rerender} = render(<Screen phase="off"/>);
  rerender(<Screen phase="busy"/>);
  rerender(<Screen phase="idle"/>);
  expect(screen.getByText('rest')).toBeTruthy();
});

test('쉬는 중에 옷장 문이 열리면 거울을 켜고, 문이 열려 있는 동안은 끄지 않는다', async () => {
  render(<Screen/>);
  await wait(0);
  door = 'open';
  await wait(2000);
  expect(screen.getByText('mirror')).toBeTruthy();
  await wait(MIRROR_IDLE + 2000);
  expect(screen.getByText('mirror')).toBeTruthy();
  door = 'closed';
  await wait(4000);
  expect(screen.getByText('rest')).toBeTruthy();
});

test('앱은 한동안 안 쓰면 쉬는 화면이 되지만, 등록·추천 중에는 그대로다', async () => {
  const {rerender} = render(<Screen busy/>);
  rerender(<Screen phase="listening" busy/>);
  await wait(APP_IDLE + 2000);
  expect(screen.getByText('app')).toBeTruthy();
  rerender(<Screen phase="listening"/>);
  await wait(APP_IDLE + 2000);
  expect(screen.getByText('rest')).toBeTruthy();
});
test('터치로 깨우면 사이트 전체를 전체 화면으로 한다(메뉴가 보인 채 주소창만 숨긴다)', () => {
  const full = vi.fn(async () => {});
  document.documentElement.requestFullscreen = full;
  render(<Screen/>);
  fireEvent.click(screen.getByRole('button', {name: '화면 켜기'}));
  expect(full).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', {name: '옷장 열기'}));
  expect(full).toHaveBeenCalledTimes(2);   // 거울에서 들어갈 때도. 이미 전체 화면이면 브라우저가 그대로 둔다
  delete document.documentElement.requestFullscreen;
});
