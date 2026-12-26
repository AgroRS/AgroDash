// Sobe o Worker de verdade (wrangler dev, banco local temporário) aberto e bloqueado.
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const TOKEN = 'kiwify-token-de-teste';
const DIA = 86_400_000;
const cwd = import.meta.dirname;
const bin = join(cwd, 'node_modules/.bin/wrangler');
const env = { ...process.env, WRANGLER_SEND_METRICS: 'false', CI: '1' };
const pastas = [], procs = [];

async function sobe(porta, bloqueado) {
  const dir = mkdtempSync(join(tmpdir(), 'dashagro-'));
  pastas.push(dir);
  execFileSync(bin, ['d1', 'migrations', 'apply', 'dashagro', '--local', '--persist-to', dir], { cwd, env, stdio: 'pipe' });
  const p = spawn(bin, ['dev', '--port', porta, '--inspector-port', porta + 100, '--persist-to', dir,
    '--var', `ACESSO_BLOQUEADO:${bloqueado}`, '--var', `KIWIFY_TOKEN:${TOKEN}`], { cwd, env, detached: true });
  procs.push(p);
  let log = '';
  p.stdout.on('data', (d) => { log += d; }); p.stderr.on('data', (d) => { log += d; });
  const base = `http://localhost:${porta}`;
  for (let i = 0; i < 80; i++) {
    try { await fetch(base); return base; } catch { await new Promise((r) => setTimeout(r, 250)); }
  }
  throw new Error(`não subiu:\n${log}`);
}

let B, A;
before(async () => { [B, A] = await Promise.all([sobe(8911, 'true'), sobe(8912, 'false')]); });
after(() => {
  for (const p of procs) try { process.kill(-p.pid); } catch {}
  for (const d of pastas) rmSync(d, { recursive: true, force: true });
});

const ver = (u, h = {}) => fetch(u, { redirect: 'manual', headers: h });
function avisa(ev, assinatura) {
  const corpo = JSON.stringify(ev);
  const s = assinatura ?? createHmac('sha1', TOKEN).update(corpo).digest('hex');
  return fetch(`${B}/kiwify?signature=${s}`, { method: 'POST', body: corpo });
}
let ip = 1;
const login = (email, codigo, origin = B, deIp = `10.0.0.${ip++}`) => fetch(`${B}/entrar`, {
  method: 'POST', redirect: 'manual', body: new URLSearchParams({ email, codigo }),
  headers: { Origin: origin, 'CF-Connecting-IP': deIp },
});
const biscoito = (r) => ({ Cookie: r.headers.get('set-cookie').split(';')[0] });
const assina = (n, dias, extra = {}) => ({
  order_id: `pedido-${n}`, order_ref: `Ref${n}`, order_status: 'paid', webhook_event_type: 'order_approved',
  subscription_id: `sub-${n}`, Customer: { email: `Cliente${n}@Teste.com` },
  Subscription: { customer_access: { access_until: new Date(Date.now() + dias * DIA).toISOString() } }, ...extra,
});

test('aberto: painel e amostra sem login', async () => {
  for (const c of ['/', '/app/', '/app/mapas_clima/mapa_chuva_rio_verde_go.png']) {
    assert.equal((await ver(A + c)).status, 200, c);
  }
  assert.equal((await ver(`${A}/entrar`)).headers.get('location'), '/app/');
});

test('bloqueado: só a amostra é pública', async () => {
  const r = await ver(`${B}/`);
  assert.equal(r.status, 200);
  assert.match(await r.text(), /Já é assinante\? Entrar/);
  assert.equal((await ver(`${B}/app/manifest.webmanifest`)).status, 200);
  for (const c of ['/app', '/app/', '/app/index.html', '/app/index', '/app/sw.js', '//app/', '/%61pp/', '/APP/',
    '/app/mapas_clima/mapa_chuva_rio_verde_go.png', '/members/', '/x/../app/', '/app/manifest.webmanifest/']) {
    const p = await ver(B + c);
    assert.equal(p.status, 302, c);
    assert.equal(p.headers.get('location'), '/entrar', c);
  }
  assert.equal((await ver(`${B}/app/`, { Cookie: `dashagro=${'a'.repeat(64)}` })).status, 302);
});

test('assinatura: vetor oficial aceito, falsa recusada', async () => {
  const corpo = '{"order_id":"9b1c2d3e-0000-4000-8000-000000000001","order_status":"paid","webhook_event_type":"order_approved"}';
  const manda = (s) => fetch(`${B}/kiwify?signature=${s}`, { method: 'POST', body: corpo });
  assert.equal((await manda('bf18f352a4f981b91dfa3f6d8742a81080ab8c86')).status, 422); // autêntico, mas sem e-mail
  assert.equal((await manda('0f18f352a4f981b91dfa3f6d8742a81080ab8c86')).status, 401);
  assert.equal((await manda('')).status, 401);
  assert.equal((await fetch(`${B}/kiwify`)).status, 405);
});

test('compra, login e reembolso', async () => {
  assert.equal((await avisa(assina(1, 30))).status, 200);
  assert.equal((await login('cliente1@teste.com', 'errado')).status, 401);
  assert.equal((await login('outro@teste.com', 'Ref1')).status, 401);
  assert.equal((await login('cliente1@teste.com', 'Ref1', 'https://malicioso.com')).status, 403);
  const r = await login(' CLIENTE1@teste.com ', '#ref1');
  assert.equal(r.status, 302);
  assert.match(r.headers.get('set-cookie'), /HttpOnly; Secure; SameSite=Lax/);
  const c = biscoito(r);
  const p = await ver(`${B}/app/`, c);
  assert.equal(p.status, 200);
  assert.equal(p.headers.get('cache-control'), 'private, no-cache');
  assert.match(await p.text(), /Resumo Executivo/i);

  await avisa(assina(1, 30, { order_status: 'refunded', webhook_event_type: 'order_refunded' }));
  assert.equal((await ver(`${B}/app/`, c)).status, 302);
  await avisa(assina(1, 30)); // aviso antigo reenviado não devolve o acesso
  assert.equal((await ver(`${B}/app/`, c)).status, 302);
  assert.equal((await login('cliente1@teste.com', 'Ref1')).status, 403);
});

test('chargeback corta mesmo com período pago', async () => {
  await avisa(assina(2, 300));
  const c = biscoito(await login('cliente2@teste.com', 'pedido-2'));
  await avisa(assina(2, 300, { order_status: 'chargedback', webhook_event_type: 'chargeback' }));
  assert.equal((await ver(`${B}/app/`, c)).status, 302);
});

test('cancelamento mantém até o fim; vencida não entra; renovação reabre', async () => {
  await avisa(assina(3, 10));
  await avisa(assina(3, 10, { webhook_event_type: 'subscription_canceled' }));
  assert.equal((await login('cliente3@teste.com', 'Ref3')).status, 302);

  await avisa(assina(4, -5));
  assert.equal((await login('cliente4@teste.com', 'Ref4')).status, 403);
  await avisa(assina(4, 25, { order_id: 'pedido-4b', order_ref: 'Ref4b', webhook_event_type: 'subscription_renewed' }));
  assert.equal((await login('cliente4@teste.com', 'Ref4')).status, 302);
  assert.equal((await login('cliente4@teste.com', 'Ref4b')).status, 302);
  await avisa(assina(5, -1)); // dentro da tolerância de 2 dias
  assert.equal((await login('cliente5@teste.com', 'Ref5')).status, 302);
});

test('não pago não libera; compra avulsa é vitalícia', async () => {
  await avisa(assina(6, 30, { order_status: 'waiting_payment', webhook_event_type: 'pix_created' }));
  await avisa(assina(6, 30, { order_status: 'refused', webhook_event_type: 'subscription_late' }));
  assert.equal((await login('cliente6@teste.com', 'Ref6')).status, 401);
  await avisa(assina(7, 0, { subscription_id: undefined, Subscription: undefined }));
  assert.equal((await login('cliente7@teste.com', 'Ref7')).status, 302);
  assert.equal((await avisa(assina(8, 0, { Subscription: {} }))).status, 422); // assinatura sem prazo não vira vitalícia
});

test('máximo de 3 aparelhos, e sair encerra a sessão', async () => {
  await avisa(assina(9, 30));
  const c = [];
  for (let i = 0; i < 4; i++) c.push(biscoito(await login('cliente9@teste.com', 'Ref9')));
  const st = await Promise.all(c.map(async (x) => (await ver(`${B}/app/`, x)).status));
  assert.deepEqual(st, [302, 200, 200, 200]);
  const s = await ver(`${B}/sair`, c[3]);
  assert.match(s.headers.get('clear-site-data'), /storage/);
  assert.equal((await ver(`${B}/app/`, c[3])).status, 302);
});

test('limite de tentativas por e-mail', async () => {
  const st = [];
  for (let i = 0; i < 11; i++) st.push((await login('alvo@teste.com', `x${i}`)).status);
  assert.deepEqual([st[9], st[10]], [401, 429]);
});
