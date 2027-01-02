# Bloqueio de acesso (pronto, desligado)

Nada desta pasta está no ar. O site continua aberto no GitHub Pages até você seguir os passos abaixo.

**Como funciona:** o Kiwify avisa cada venda → o acesso é gravado para aquele e-mail → a pessoa entra em
`/entrar` com o **e-mail da compra + código do pedido**. Não precisa de domínio nem de envio de e-mail.

| Situação | O que acontece |
|---|---|
| Compra ou renovação paga | Libera até o fim do período pago |
| Renovação em atraso | 2 dias de tolerância, depois fecha |
| Cancelamento | Mantém até o fim do período pago |
| Reembolso ou chargeback | Corta na hora |
| Mais de 3 aparelhos | O mais antigo sai |

## Para ligar

1. **Cloudflare:** crie uma conta gratuita. Nesta pasta: `npm install` e `npx wrangler login`.
2. **Banco:** `npx wrangler d1 create dashagro`, copie o `database_id` para `wrangler.jsonc` e rode
   `npx wrangler d1 migrations apply dashagro --remote`.
3. **Primeira publicação, ainda aberta:** `npm run build && npx wrangler deploy`. O endereço será
   `https://dashagro.<sua-conta>.workers.dev`.
4. **Token:** invente um token longo e aleatório e grave com `npx wrangler secret put KIWIFY_TOKEN`.
   Nunca coloque o token no código.
5. **Kiwify:** crie um webhook só para este produto, com o mesmo token e a URL
   `https://dashagro.<sua-conta>.workers.dev/kiwify`. Ative: compra aprovada, reembolsada, chargeback e
   assinatura renovada, cancelada e com plano trocado. Use **Testar Webhook**: a resposta deve ser `200`.
   Um `422` significa que faltou algum dado no aviso; veja em Ver logs.
6. **Compra real de teste:** confirme que o código do pedido aparece para o comprador e que o login funciona.
7. **Bloquear:** em `wrangler.jsonc`, mude `ACESSO_BLOQUEADO` para `"true"` e publique de novo.
8. **Atualização automática:** no painel da Cloudflare, conecte o repositório ao Worker (Workers Builds) com
   diretório `acesso`, build `npm run build` e deploy `npx wrangler deploy`.
9. **Fechar o site antigo, por último:** desative o GitHub Pages e deixe o repositório privado.
   Sem este passo o painel continua aberto no endereço antigo.

Para reabrir: volte `ACESSO_BLOQUEADO` para `"false"` e publique.

**Quem comprou antes do passo 5** não foi registrado. Para liberar à mão (`ate` em milissegundos):

```
npx wrangler d1 execute dashagro --remote --command "INSERT INTO acessos (id,email,ate) VALUES ('ID_DA_ASSINATURA','email@em.minusculas',1830000000000); INSERT INTO pedidos VALUES ('ID_DO_PEDIDO','CODIGO','ID_DA_ASSINATURA');"
```

## Ainda não confirmado

- Os campos `Customer.email` e `Product.product_id` não estão detalhados na documentação do Kiwify; o passo 5 confirma.
- Se o comprador vê o código do pedido no e-mail da compra; o passo 6 confirma.

## Testes

`npm test` sobe o servidor localmente, com banco temporário, e testa os modos aberto e bloqueado.
