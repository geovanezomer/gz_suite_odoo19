# 19.0.1.1.0 — revisão técnica

## Correções críticas
- `groups_id` → `group_ids` (Odoo 19): views com grupo falhavam e a página sumia.
- Cada registro importado roda em `cr.savepoint()`: no Odoo 19 o INSERT ocorre
  antes das constraints, e registros inválidos ficavam gravados.
- Id de anexo não exportado vira `0` (imagem vazia + log), em vez de apontar
  para outro arquivo da base de destino. Opção `keep_unmapped_ids` para restaurações.

## Fidelidade do clone
- Opção "Clone completo": exporta todas as views do site (inclusive desativadas
  e opções do editor).
- Tema da origem carregado no novo site, se instalado no destino.
- Views: ordenação topológica, pai resolvido só no site de destino ou genérico,
  upsert por (key, website) — sem homepage duplicada; filhas reapontadas (COW).
- Traduções (JSONB) de views, SEO, menus e filtros preservadas em todos os idiomas;
  idiomas e idioma padrão copiados.
- Biblioteca de mídia (`res_model='ir.ui.view'`), anexos tipo URL, `original_id`
  e `data-original-id` preservados.
- `data-filter-id` remapeado; filtros padrão por xml_id; `ir.filters` do usuário recriado.
- SCSS/JS `/_custom/` e `ir.asset` com upsert (sem duplicar os do tema).
- Senha de página (admin), `route_id` de redirecionamento 308.

## Segurança e operação
- Importação restrita a `base.group_system`.
- Chaves de API só exportadas por administrador.
- Anexos privados de outros modelos não são exportados.
- Checagem de versão do Odoo e limite do ZIP descompactado
  (`website_export_import.max_unzipped_mb`, padrão 2048).
- Log na exportação; limpeza dos caches assets, templates e routing.
