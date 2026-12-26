// Controle de acesso do DashAgro (Cloudflare Worker). Como ligar: LEIAME.md.
const DIA = 86_400_000;
const HORA = 3_600_000;
const VITALICIO = Number.MAX_SAFE_INTEGER;
const TOLERANCIA = 2 * DIA; // a renovação é cobrada no dia em que o período termina
const SESSAO_DIAS = 30;
const MAX_SESSOES = 3; // aparelhos por assinante; o mais antigo sai
const MAX_POR_IP = 20; // tentativas de login por hora
const MAX_POR_EMAIL = 10;
const COOKIE = 'dashagro';

// Só isto é público. Qualquer outro caminho exige login.
const PUBLICOS = new Set([
  '/', '/index.html', '/app/manifest.webmanifest',
  '/app/icon-192.png', '/app/icon-512.png', '/app/icon-512-maskable.png',
]);
const LIBERAM = new Set(['order_approved', 'subscription_renewed', 'subscription_plan_changed']);

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (pathname === '/kiwify') return kiwify(request, env);
    if (pathname === '/sair') return sair(request, env);

    // só o texto exato "false" abre: um erro de digitação não expõe o painel
    const aberto = env.ACESSO_BLOQUEADO === 'false';
    if (pathname === '/entrar') return aberto ? ir('/app/') : entrar(request, env);
    if (aberto || PUBLICOS.has(pathname)) return env.ASSETS.fetch(request);
    if (!(await sessaoValida(request, env))) return ir('/entrar');

    const r = await env.ASSETS.fetch(request);
    const resposta = new Response(r.body, r);
    resposta.headers.set('Cache-Control', 'private, no-cache');
    return resposta;
  },
};

// ---------- avisos de venda do Kiwify ----------
// https://docs.kiwify.com.br/api-reference/webhooks/receiving
// As regras só avançam (o prazo só cresce, a revogação não volta), então aviso
// repetido, fora de ordem ou reenviado por terceiros não muda o resultado.
async function kiwify(request, env) {
  if (request.method !== 'POST') return texto('método não permitido', 405);
  if (!env.KIWIFY_TOKEN) return texto('KIWIFY_TOKEN não configurado', 503);
  const corpo = await request.arrayBuffer();
  const assinatura = new URL(request.url).searchParams.get('signature') || '';
  if (!(await assinaturaValida(corpo, assinatura, env.KIWIFY_TOKEN))) return texto('assinatura inválida', 401);

  let ev;
  try { ev = JSON.parse(new TextDecoder().decode(corpo)); } catch { return texto('JSON inválido', 400); }
  const tipo = ev.webhook_event_type;
  const revoga = ['refunded', 'chargedback'].includes(ev.order_status)
    || ['order_refunded', 'chargeback'].includes(tipo);
  if (!revoga && !LIBERAM.has(tipo)) return texto('ignorado');
  if (tipo === 'order_approved' && ev.order_status !== 'paid') return texto('ignorado');

  if (env.KIWIFY_PRODUTO_ID && ev.Product?.product_id !== env.KIWIFY_PRODUTO_ID) {
    console.warn('aviso de outro produto', tipo, ev.order_id, ev.Product?.product_id);
    return texto('outro produto');
  }

  const id = ev.subscription_id || ev.order_id;
  const email = normaliza(ev.Customer?.email);
  let ate = 0;
  if (!revoga) {
    ate = ev.subscription_id
      ? Date.parse(ev.Subscription?.customer_access?.access_until || ev.Subscription?.next_payment)
      : VITALICIO;
  }
  if (!id || !email || Number.isNaN(ate)) {
    // responde erro para o aviso aparecer como falha nos logs do Kiwify
    console.error('aviso incompleto', tipo, ev.order_id, { id: !!id, email: !!email, ate });
    return texto('faltam dados no aviso', 422);
  }

  const comandos = [
    env.DB.prepare(
      `INSERT INTO acessos (id, email, ate, revogado) VALUES (?1, ?2, ?3, ?4)
       ON CONFLICT (id) DO UPDATE SET ate = MAX(ate, excluded.ate), revogado = MAX(revogado, excluded.revogado)`,
    ).bind(id, email, ate, revoga ? 1 : 0),
  ];
  if (ev.order_id) {
    comandos.push(env.DB.prepare('INSERT OR IGNORE INTO pedidos (order_id, order_ref, acesso_id) VALUES (?1, ?2, ?3)')
      .bind(ev.order_id, ev.order_ref || null, id));
  }
  await env.DB.batch(comandos);
  return texto('ok');
}

async function assinaturaValida(corpo, hex, token) {
  if (!/^[0-9a-f]{40}$/.test(hex)) return false;
  const chave = await crypto.subtle.importKey(
    'raw', new TextEncoder().encode(token), { name: 'HMAC', hash: 'SHA-1' }, false, ['verify']);
  // verify compara em tempo constante
  return crypto.subtle.verify('HMAC', chave, Uint8Array.from(hex.match(/../g), (h) => parseInt(h, 16)), corpo);
}

// ---------- login ----------
async function entrar(request, env) {
  if (request.method === 'GET') return (await sessaoValida(request, env)) ? ir('/app/') : pagina();
  if (request.method !== 'POST') return texto('método não permitido', 405);
  if (request.headers.get('Origin') !== new URL(request.url).origin) return texto('origem inválida', 403);

  let dados;
  try { dados = await request.formData(); } catch { return pagina('Preencha o e-mail e o código.', 400); }
  const email = normaliza(dados.get('email'));
  const codigo = String(dados.get('codigo') || '').trim().replace(/^#/, '');
  if (!email || !codigo || email.length > 254 || codigo.length > 64) {
    return pagina('Preencha o e-mail e o código.', 400);
  }

  const agora = Date.now();
  if (await excedeu(env, email, request.headers.get('CF-Connecting-IP') || '', agora)) {
    return pagina('Muitas tentativas. Tente de novo em uma hora.', 429);
  }

  const acesso = await env.DB.prepare(
    `SELECT a.id, a.ate, a.revogado FROM acessos a JOIN pedidos p ON p.acesso_id = a.id
     WHERE a.email = ?1 AND (p.order_ref = ?2 OR p.order_id = ?3)
     ORDER BY a.revogado, a.ate DESC LIMIT 1`,
  ).bind(email, codigo, codigo.toLowerCase()).first();
  if (!acesso) return pagina('E-mail ou código não encontrado. Use os mesmos dados da compra no Kiwify.', 401);
  if (acesso.revogado || acesso.ate + TOLERANCIA < agora) {
    return pagina('Sua assinatura não está ativa. Renove para voltar a acessar.', 403);
  }

  const token = [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, '0')).join('');
  await env.DB.batch([
    env.DB.prepare('INSERT INTO sessoes (hash, acesso_id, criada) VALUES (?1, ?2, ?3)')
      .bind(await sha256(token), acesso.id, agora),
    env.DB.prepare(
      `DELETE FROM sessoes WHERE acesso_id = ?1 AND hash NOT IN
       (SELECT hash FROM sessoes WHERE acesso_id = ?1 ORDER BY criada DESC, rowid DESC LIMIT ?2)`,
    ).bind(acesso.id, MAX_SESSOES),
    env.DB.prepare('DELETE FROM sessoes WHERE criada < ?1').bind(agora - SESSAO_DIAS * DIA),
  ]);
  return ir('/app/', { 'Set-Cookie': cookie(token, SESSAO_DIAS * 86_400) });
}

async function excedeu(env, email, ip, agora) {
  const hora = Math.floor(agora / HORA);
  const conta = (chave) => env.DB.prepare(
    `INSERT INTO tentativas (chave, hora, n) VALUES (?1, ?2, 1)
     ON CONFLICT (chave, hora) DO UPDATE SET n = n + 1 RETURNING n`,
  ).bind(chave, hora);
  const [porIp, porEmail] = await env.DB.batch([
    conta(`ip:${ip}`), conta(`email:${email}`),
    env.DB.prepare('DELETE FROM tentativas WHERE hora < ?1').bind(hora),
  ]);
  return porIp.results[0].n > MAX_POR_IP || porEmail.results[0].n > MAX_POR_EMAIL;
}

// Consulta o banco a cada pedido: reembolso corta o acesso na hora.
async function sessaoValida(request, env) {
  const token = lerCookie(request);
  if (!token) return false;
  const agora = Date.now();
  return !!(await env.DB.prepare(
    `SELECT 1 FROM sessoes s JOIN acessos a ON a.id = s.acesso_id
     WHERE s.hash = ?1 AND s.criada > ?2 AND a.revogado = 0 AND a.ate > ?3`,
  ).bind(await sha256(token), agora - SESSAO_DIAS * DIA, agora - TOLERANCIA).first());
}

async function sair(request, env) {
  const token = lerCookie(request);
  if (token) await env.DB.prepare('DELETE FROM sessoes WHERE hash = ?1').bind(await sha256(token)).run();
  // apaga também a cópia offline guardada pelo aplicativo (sw.js)
  return ir('/', { 'Set-Cookie': cookie('', 0), 'Clear-Site-Data': '"cache", "storage"' });
}

// ---------- utilidades ----------
const normaliza = (v) => String(v || '').trim().toLowerCase();
const cookie = (valor, segundos) => `${COOKIE}=${valor}; Path=/; Max-Age=${segundos}; HttpOnly; Secure; SameSite=Lax`;
const lerCookie = (request) =>
  (request.headers.get('Cookie') || '').match(new RegExp(`(?:^|;\\s*)${COOKIE}=([0-9a-f]{64})(?:;|$)`))?.[1];
const texto = (msg, status = 200) => new Response(msg, { status, headers: { 'Cache-Control': 'no-store' } });
const ir = (destino, extra = {}) =>
  new Response(null, { status: 302, headers: { Location: destino, 'Cache-Control': 'no-store', ...extra } });
async function sha256(t) {
  const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(t));
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

function pagina(erro = '', status = 200) {
  return new Response(`<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Entrar · DashAgro</title>
<style>
  *{box-sizing:border-box} body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:#0a1d2b;color:#e8f1f3;font-family:system-ui,sans-serif}
  main{width:100%;max-width:400px;background:#122f44;border:1px solid #1e4560;border-radius:10px;padding:28px}
  .tag{display:inline-block;border:1px solid #e8734a;color:#e8734a;font:12px monospace;letter-spacing:.25em;padding:6px 10px;border-radius:3px}
  h1{font-size:22px;margin:18px 0 6px} p{color:#9fb4bf;font-size:14px;line-height:1.5;margin:0 0 18px}
  label{display:block;font-size:13px;margin:14px 0 6px}
  input{width:100%;padding:12px;font-size:16px;border-radius:6px;border:1px solid #2f5f80;background:#0a1d2b;color:#e8f1f3}
  button{width:100%;margin-top:20px;padding:13px;font-size:16px;font-weight:700;border:0;border-radius:6px;background:#e8734a;color:#0a1d2b;cursor:pointer}
  :focus-visible{outline:2px solid #e0a938;outline-offset:2px}
  .erro{background:#3a2326;border-left:3px solid #ef6a6a;color:#ffd9d9;padding:10px 12px;border-radius:4px}
  a{color:#5cc4bc} .pe{margin:20px 0 0;font-size:13px}
</style></head><body><main>
<span class="tag">DASHAGRO</span>
<h1>Entrar no painel</h1>
<p>Use o e-mail da compra e o código do pedido do Kiwify.</p>
${erro ? `<p class="erro" role="alert">${erro}</p>` : ''}
<form method="post" action="/entrar">
<label for="email">E-mail da compra</label><input id="email" name="email" type="email" autocomplete="email" required maxlength="254">
<label for="codigo">Código do pedido</label><input id="codigo" name="codigo" autocomplete="off" autocapitalize="off" spellcheck="false" required maxlength="64">
<button>Entrar</button></form>
<p class="pe">Ainda não assina? <a href="https://pay.kiwify.com.br/MxvMsLl">Conheça o plano</a> · <a href="/">Ver amostra grátis</a></p>
</main></body></html>`, {
    status,
    headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'no-store',
      'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
      'Referrer-Policy': 'same-origin',
    },
  });
}
