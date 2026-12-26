-- Um acesso por assinatura (subscription_id) ou por compra avulsa (order_id).
CREATE TABLE acessos (
  id       TEXT PRIMARY KEY,
  email    TEXT NOT NULL,
  ate      INTEGER NOT NULL,           -- fim do período pago, em ms (UTC)
  revogado INTEGER NOT NULL DEFAULT 0  -- 1 = reembolso ou chargeback; não volta atrás
);
CREATE INDEX acessos_email ON acessos (email);

-- Cada cobrança gera um pedido novo; qualquer código da assinatura serve para entrar.
CREATE TABLE pedidos (
  order_id  TEXT PRIMARY KEY,
  order_ref TEXT COLLATE NOCASE,
  acesso_id TEXT NOT NULL
);
CREATE INDEX pedidos_acesso ON pedidos (acesso_id);

CREATE TABLE sessoes (
  hash      TEXT PRIMARY KEY,          -- SHA-256 do cookie; o cookie em si não é guardado
  acesso_id TEXT NOT NULL,
  criada    INTEGER NOT NULL
);
CREATE INDEX sessoes_acesso ON sessoes (acesso_id);

CREATE TABLE tentativas (
  chave TEXT NOT NULL,                 -- "ip:..." ou "email:..."
  hora  INTEGER NOT NULL,
  n     INTEGER NOT NULL,
  PRIMARY KEY (chave, hora)
);
