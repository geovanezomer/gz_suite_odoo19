# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior a esta versão não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.1.3.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove a função `nome_ga4` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).

## 19.0.1.3.0 — 2026-10-16 (upgrade do autoatendimento: nenhum rastreador em página com token)

MINOR. Sem migração. Achados A18 e A18b do conselho do autoatendimento.

### O que muda para quem usa

- **Páginas privadas deixam de carregar Pixel, GTM/GA4 e Clarity**: assinatura e verificação
  (`/gz/sign/`, `/gz/verificar`), termos assinados (`/gz/termos/`), retomada, convite e
  documentos do autoatendimento (`/adesao/r/`, `/adesao/k/`, `/adesao/documentos/`), emissão
  (`/emitir/`), portal (`/my`), troca de senha e cadastro (`/web/reset_password`, `/web/signup`).
  O Pixel e o GA4 mandam o endereço inteiro ao Meta e ao Google, e o Clarity grava a tela: o token
  da assinatura, dos documentos ou dos termos iria junto. Vale também com o idioma na frente
  (`/pt_BR/gz/sign/...`). Os eventos guardados na sessão não se perdem: saem na próxima página
  pública.
- **O cache de página do site não guarda mais a página de um visitante para servir a todos.**
  Antes, o HTML com os eventos da sessão (e-mail e telefone para o GTM) ou com a correspondência
  avançada do Pixel podia ir para o próximo visitante; e, se o primeiro fosse um robô, a página
  ficava sem rastreador para todos.
- Páginas públicas comuns: **nada muda**.

### Configuração

- Parâmetro do sistema `gz_tracking.caminhos_privados` (opcional): prefixos separados por
  vírgula. Gravado, **substitui** a lista padrão; vazio (ou só vírgulas) = a lista padrão. A
  decisão é só pelo caminho (uma decisão por visitante ficaria congelada no cache).

### Para quem programa

- `gz.tracking._gz_caminhos_privados()`, `_gz_caminho_privado(caminho)`; constantes
  `PARAM_CAMINHOS_PRIVADOS`, `CAMINHOS_PRIVADOS_PADRAO` (`models/gz_tracking.py`).
- `models/website_page.py` (novo): `website.page._allow_to_use_cache` e
  `_allow_cache_insertion` (ganchos do próprio Odoo 19) consultam
  `gz.tracking._gz_visita_pessoal()` / `_gz_pagina_pessoal()`; a marca da requisição é
  `MARCA_PAGINA_PESSOAL`.
- Testes: `tests/test_tracking.py` (`gz_up_ad1t`, `gz_up_inta1`: duas sessões, a segunda não
  recebe os eventos da primeira).
