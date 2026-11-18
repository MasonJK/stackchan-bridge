const $ = id => document.getElementById(id);
const LABELS = {
  IDLE: '가끔 고개를 움직이며 대기',
  THINKING: '처리 중으로 감지됨 · 고개를 좌우로 기울임',
  RESPONDING: '응답이 표시되는 중 · 고개를 끄덕임',
  WAITING_USER: '다음 입력을 받을 준비가 된 화면',
  UNKNOWN: '활동을 확인할 수 없음',
  ERROR: '연결된 활동 소스에서 오류 보고',
};

class Simulator {
  constructor(robot) {
    this.robot = robot;
    this.head = robot.querySelector('.head');
    this.reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    this.apply({expression: 'uncertain'});
    requestAnimationFrame(this.frame);
  }

  // Robot adapters consume the expression and bounded pan/tilt gesture together.
  apply(command) {
    if (this.command === command) return;
    this.command = command;
    this.startedAt = performance.now();
    this.robot.dataset.expression = command.expression;
  }

  frame = now => {
    const {motion} = this.command;
    let pan = 0;
    let tilt = 0;

    if (motion && motion.move_ms && !this.reducedMotion.matches) {
      const elapsed = Math.max(0, now - this.startedAt);
      const phase = motion.repeat_ms ? elapsed % motion.repeat_ms : elapsed;
      const progress = Math.min(1, phase / motion.move_ms);
      const envelope = Math.sin(Math.PI * progress);
      pan = motion.pan_degrees * envelope * Math.sin(2 * Math.PI * progress);
      tilt = motion.tilt_degrees * envelope * Math.cos(2 * Math.PI * progress);
    }

    const delta = Math.min(100, now - (this.previousFrame ?? now));
    this.previousFrame = now;
    const blend = 1 - Math.exp(-delta / 85);
    this.pan = (this.pan ?? 0) * (1 - blend) + pan * blend;
    this.tilt = (this.tilt ?? 0) * (1 - blend) + tilt * blend;
    this.head.style.transform =
      `perspective(450px) rotateY(${this.pan.toFixed(3)}deg) rotateX(${this.tilt.toFixed(3)}deg)`;
    requestAnimationFrame(this.frame);
  };
}

const robot = new Simulator($('robot'));
let displayedState;

function display(state, behavior) {
  if (displayedState !== state) {
    displayedState = state;
    robot.apply(behavior);
    $('state').textContent = state;
    $('behavior').textContent = LABELS[state];
  }
}

async function request(path, method, payload) {
  const response = await fetch(path, {
    method,
    headers: payload ? {'Content-Type': 'application/json'} : {},
    body: payload ? JSON.stringify(payload) : undefined,
  });
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response.json();
}

function onClick(id, callback) {
  $(id).onclick = async () => {
    try {
      $('notice').textContent = await callback();
    } catch (error) {
      $('notice').textContent = error.message;
    }
  };
}

onClick('select', async () => {
  const url = new URL($('url').value.trim());
  const match = url.origin === 'https://chatgpt.com' &&
    url.pathname.match(/^\/c\/([a-zA-Z0-9-]{1,160})\/?$/);
  if (!match) throw new Error('ChatGPT /c/ 형식의 URL만 지원해.');
  await request('/api/target', 'POST', {provider: 'chatgpt_web', conversation_id: match[1]});
  return '채팅을 선택했어. 자동 감지를 시작하려면 Chrome 확장 프로그램에서 연결해.';
});

onClick('disconnect', async () => {
  await request('/api/target', 'DELETE');
  return '연결 해제 완료';
});

onClick('send', async () => {
  const {accepted} = await request('/api/demo', 'POST', {state: $('testState').value});
  return accepted ? '테스트 이벤트 전송 완료' : '실제 대화가 선택되어 있어.';
});

function connect() {
  const ws = new WebSocket(new URL('/ws/state', location.href));
  ws.onopen = () => { $('connection').textContent = '로컬 서버 연결됨'; };
  ws.onmessage = event => {
    const {state, behavior, target} = JSON.parse(event.data);
    display(state, behavior);
    $('target').textContent = target
      ? `현재 선택: ${target.provider} / ${target.conversation_id}`
      : '현재 선택: 없음';
    $('send').disabled = Boolean(target && target.provider !== 'demo');
  };
  ws.onclose = () => {
    $('connection').textContent = '연결 끊김';
    display('UNKNOWN', {expression: 'uncertain'});
    setTimeout(connect, 1500);
  };
}

connect();
