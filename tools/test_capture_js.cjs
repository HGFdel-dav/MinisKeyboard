// Executes the production capture JS in a fake browser/media environment.
// No microphone, network, speech engine, WebKit or device is used.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const path = require('path');
const source = fs.readFileSync(process.argv[2] || path.join(__dirname,
  '../Packages/HamsterKeyboardKit/Sources/Resources/MinisVoice/minis-capture.js'), 'utf8');
function deferred() { let resolve, reject; const promise = new Promise((a,b) => { resolve=a; reject=b; }); return {promise,resolve,reject}; }
function environment(options = {}) {
  const posts = [], tracks = [], contexts = [], timers = new Map(), events = new Map();
  let now = 0, calls = 0, nextTimer = 1;
  const permission = deferred(), secondPermission = deferred(), resumed = deferred();
  function stream() {
    const track = { stopped: 0, onended: null, stop() { this.stopped++; } };
    tracks.push(track);
    return { getTracks: () => [track], getAudioTracks: () => [track] };
  }
  function node() { return { connects:0, disconnects:0, gain:{value:1}, connect() {this.connects++;}, disconnect() {this.disconnects++;} }; }
  class Context {
    constructor() { this.sampleRate=options.rate || 48000; this.state='running'; this.closed=0; this.destination={}; contexts.push(this); }
    resume() { return options.resumePending ? resumed.promise : Promise.resolve(); }
    close() { this.closed++; this.state='closed'; return Promise.resolve(); }
    createScriptProcessor() { this.processor=node(); return this.processor; }
    createGain() { this.sink=node(); return this.sink; }
    createMediaStreamSource() { this.source=node(); return this.source; }
  }
  const sandbox = {
    minisCaptureSessionID:'test-session',
    webkit:{messageHandlers:{minisCapture:{postMessage:m => posts.push(JSON.parse(JSON.stringify(m)))}}},
    navigator:{ mediaDevices: { getUserMedia() {
      calls++;
      if (options.reject) return Promise.reject(new Error('PRIVATE-ERROR-TEXT'));
      return options.pending ? (calls === 1 ? permission.promise : secondPermission.promise) : Promise.resolve(stream());
    }}},
    AudioContext:Context, performance:{now:() => now},
    setInterval(fn) { const id=nextTimer++;timers.set(id,fn);return id; },
    clearInterval(id) {timers.delete(id);},
    addEventListener(name,fn) {events.set(name,fn);},
    btoa:s => Buffer.from(s,'binary').toString('base64'),
    Int16Array,Uint8Array,DataView,Number,Math,Object,Error
  };
  if (options.audioSession) sandbox.navigator.audioSession = { type:'auto', onstatechange:null };
  sandbox.window=sandbox;
  vm.createContext(sandbox); vm.runInContext(source,sandbox);
  return {
    sandbox,posts,tracks,contexts,timers,events,permission,secondPermission,resumed,stream,
    calls:() => calls,
    time(t) {now=t;},
    tick() {for (const fn of Array.from(timers.values())) fn();},
    pcm(input) {contexts.at(-1).processor.onaudioprocess({inputBuffer:{getChannelData:() => Float32Array.from(input)}});},
    start:() => sandbox.minisStartCapture(), stop:() => sandbox.minisStopCapture(),
    heart:() => sandbox.minisCaptureHeartbeat()
  };
}
const tests=[];
function test(name, fn) { tests.push([name,fn]); }
test('startup has no microphone/context/timer', () => {
  const e=environment();assert.equal(e.calls(),0);assert.equal(e.contexts.length,0);assert.equal(e.timers.size,0);
  assert.deepEqual(e.posts,[{token:'test-session',type:'ready'}]);
});
test('only one pending microphone acquisition', async () => {
  const e=environment({pending:true});const p=e.start();await e.start();assert.equal(e.calls(),1);
  e.stop();e.permission.resolve(e.stream());await p;assert.equal(e.tracks[0].stopped,1);
});
test('cancel before permission closes late tracks', async () => {
  const e=environment({pending:true});const p=e.start();e.stop();e.permission.resolve(e.stream());await p;
  assert.equal(e.tracks[0].stopped,1);assert.equal(e.contexts.length,0);assert.equal(e.posts.length,1);assert.equal(e.timers.size,0);
});
test('cancel during resume cleans resources without started', async () => {
  const e=environment({resumePending:true});const p=e.start();await new Promise(resolve => setImmediate(resolve));
  e.stop();e.resumed.resolve();await p;
  assert.equal(e.tracks[0].stopped,1);assert.equal(e.contexts[0].closed,1);assert.equal(e.posts.length,1);
});
test('started and PCM tagged and sequenced', async () => {
  const e=environment();await e.start();e.pcm(new Array(1024).fill(0.5));e.pcm(new Array(1024).fill(0.25));
  const chunks=e.posts.filter(x=>x.type==='pcm');assert.equal(chunks.length,2);assert.equal(chunks[0].seq,0);assert.equal(chunks[1].seq,1);
  assert.ok(chunks.every(x=>x.token==='test-session' && Buffer.from(x.data,'base64').length<=4096));e.stop();
});
test('production resampler preserves duration across 44.1k boundaries', async () => {
  const e=environment({rate:44100});await e.start();
  for(let i=0;i<100;i++) e.pcm(new Array(1024).fill(0.5));
  const count=e.posts.filter(x=>x.type==='pcm').reduce((n,x)=>n+Buffer.from(x.data,'base64').length/2,0);
  assert.ok(Math.abs(count-Math.floor(102400*16000/44100))<=1);e.stop();
});
test('PCM clipping/non-finite conversion/little endian', async () => {
  const e=environment({rate:16000});await e.start();e.pcm([-2,2,NaN,Infinity,0.5]);
  const b=Buffer.from(e.posts.at(-1).data,'base64');
  assert.deepEqual(Array.from({length:b.length/2},(_,i)=>b.readInt16LE(i*2)),[-32767,32767,0,0,16383]);e.stop();
});
test('stop clears callbacks and closes all resources exactly once', async () => {
  const e=environment({audioSession:true});await e.start();const c=e.contexts[0], callback=c.processor.onaudioprocess;
  e.stop();e.stop();assert.equal(e.tracks[0].stopped,1);assert.equal(c.closed,1);assert.equal(c.processor.onaudioprocess,null);
  const before=e.posts.length;callback({inputBuffer:{getChannelData:()=>new Float32Array(1024).fill(1)}});assert.equal(e.posts.length,before);
  assert.equal(e.timers.size,0);assert.equal(e.sandbox.navigator.audioSession.type,'auto');
});
test('watchdog covers pending permission', async () => {
  const e=environment({pending:true});const p=e.start();e.time(3501);e.tick();
  e.permission.resolve(e.stream());await p;assert.equal(e.tracks[0].stopped,1);assert.equal(e.posts.at(-1).reason,'heartbeat');
});
test('watchdog closes live capture without native heartbeat', async () => {
  const e=environment();await e.start();e.time(3501);e.tick();assert.equal(e.tracks[0].stopped,1);assert.equal(e.contexts[0].closed,1);
});
test('absolute maximum duration does not renew with heartbeat', async () => {
  const e=environment();await e.start();e.time(60001);e.heart();e.tick();assert.equal(e.posts.at(-1).reason,'duration');assert.equal(e.tracks[0].stopped,1);
});
test('pagehide stops capture', async () => {
  const e=environment();await e.start();e.events.get('pagehide')();assert.equal(e.tracks[0].stopped,1);assert.equal(e.timers.size,0);
});
test('old late permission does not stop new recording', async () => {
  const e=environment({pending:true});const a=e.start();e.stop();const b=e.start();
  e.secondPermission.resolve(e.stream());await b;
  assert.equal(e.tracks[0].stopped,0);
  e.permission.resolve(e.stream());await a;
  assert.equal(e.tracks[1].stopped,1);assert.equal(e.tracks[0].stopped,0);
  assert.equal(e.posts.filter(x=>x.type==='started').length,1);e.stop();
  assert.equal(e.tracks[0].stopped,1);
});
test('unsupported sample rate fails closed', async () => {
  const e=environment({rate:8000});await e.start();assert.equal(e.posts.at(-1).reason,'capture-failed');assert.equal(e.tracks[0].stopped,1);
});
test('permission rejection has fixed non-sensitive error', async () => {
  const e=environment({reject:true});await e.start();assert.equal(e.posts.at(-1).reason,'capture-failed');
  assert.ok(!JSON.stringify(e.posts).includes('PRIVATE'));assert.equal(e.timers.size,0);
});
test('oversized audio callback fails instead of allocating unbounded PCM', async () => {
  const e=environment();await e.start();e.pcm(new Array(4096).fill(1));assert.equal(e.posts.at(-1).reason,'chunk-size');assert.equal(e.tracks[0].stopped,1);
});
(async () => {
  for(const [name,fn] of tests) {await fn();console.log('PASS',name);}
  console.log(JSON.stringify({tests:tests.length,failed:0,real_microphone:false,webkit:false}));
})().catch(e=>{console.error(e.stack);process.exit(1);});
