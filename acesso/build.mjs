// Monta dist/ com o que vai ao ar: a amostra grátis na raiz e o painel em /app/.
// Só copia; o site atual (GitHub Pages) não é alterado.
import { cpSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const aqui = import.meta.dirname;
const raiz = join(aqui, '..');
const dist = join(aqui, 'dist');

const membros = readdirSync(join(raiz, 'members'));
if (membros.length !== 1) throw new Error(`esperava 1 pasta em members/, achei ${membros.length}`);

rmSync(dist, { recursive: true, force: true });
cpSync(join(raiz, 'members', membros[0]), join(dist, 'app'), { recursive: true });

const amostra = readFileSync(join(raiz, 'index.html'), 'utf8');
const marca = '  <p class="hero-sub">';
if (amostra.split(marca).length !== 2) throw new Error('ponto do link "Entrar" não encontrado na amostra');
const entrar = '  <p style="margin:0 0 14px;"><a href="/entrar" style="color:var(--teal);">Já é assinante? Entrar →</a></p>\n';
writeFileSync(join(dist, 'index.html'), amostra.replace(marca, entrar + marca));
console.log('dist/ pronta');
