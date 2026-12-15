# Suíte Odoo 19 da Convsul

- Raiz: módulos da suíte (`gz_*`, `whatsapp_mkt`, `payment_asaas_novo`) e `scripts/`.
- `terceiros/`: módulos de terceiros instalados em produção (OCA, l10n_br, Cybrosys, MuK e outros). **Não alterar** (regra do projeto).
- `main` = o que está em produção. Cada pacote entra num ramo próprio e vai para `main` depois de instalado no VPS.
- Addons path: `<repo>,<repo>/terceiros`.
