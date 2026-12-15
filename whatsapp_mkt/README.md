# WhatsApp Launch Manager
## Módulo Odoo 19 — Fase 1

Gestão completa de lançamentos via grupos WhatsApp, integrado nativamente ao Discuss do Odoo.

---

## Instalação no VPS

### 1. Copiar o módulo
```bash
sudo cp -r whatsapp_mkt /opt/odoo/addons/
sudo chown -R odoo:odoo /opt/odoo/addons/whatsapp_mkt
sudo systemctl restart odoo
```

### 2. Instalar no Odoo
- Ativar modo desenvolvedor
- Apps → Atualizar lista → Buscar "WhatsApp Launch Manager" → Instalar

---

## Instalação da Evolution API no VPS

```bash
# Via Docker (recomendado)
docker run -d \
  --name evolution-api \
  -p 8080:8080 \
  -e SERVER_URL=https://evolution.seudominio.com \
  -e AUTHENTICATION_API_KEY=sua-chave-aqui \
  -e AUTHENTICATION_EXPOSE_IN_FETCH_INSTANCES=true \
  atendai/evolution-api:latest
```

### Criar instância e conectar WhatsApp
```bash
# Criar instância
curl -X POST https://evolution.seudominio.com/instance/create \
  -H "apikey: sua-chave-aqui" \
  -H "Content-Type: application/json" \
  -d '{"instanceName": "minha-instancia", "qrcode": true}'

# Ver QR Code para conectar o WhatsApp
curl https://evolution.seudominio.com/instance/connect/minha-instancia \
  -H "apikey: sua-chave-aqui"
# Abra a URL retornada no browser e escaneie com o WhatsApp
```

### Configurar Webhook da Evolution para o Odoo
```bash
curl -X POST https://evolution.seudominio.com/webhook/set/minha-instancia \
  -H "apikey: sua-chave-aqui" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://seuodoo.com/wl/webhook/evolution",
    "webhook_by_events": true,
    "webhook_base64": false,
    "events": [
      "MESSAGES_UPSERT",
      "GROUP_PARTICIPANTS_UPDATE"
    ]
  }'
```

---

## Configuração no Odoo

Launch Manager → ⚙️ Configurações:
- **URL da Evolution API**: `https://evolution.seudominio.com`
- **API Key**: chave configurada na Evolution
- **Nome da instância**: `minha-instancia`
- **URL base do redirecionamento**: `https://seuodoo.com`
- **Limite padrão por grupo**: `1000`

---

## Como criar um lançamento

### 1. Cadastrar grupos no WhatsApp
Crie os grupos manualmente no WhatsApp primeiro.

Para pegar o ID do grupo via Evolution API:
```bash
curl https://evolution.seudominio.com/group/fetchAllGroups/minha-instancia?getParticipants=false \
  -H "apikey: sua-chave-aqui"
# Retorna lista de grupos com IDs no formato 120363xxxxxx@g.us
```

### 2. Criar o lançamento no Odoo
- Launch Manager → Lançamentos → Novo
- Preencher nome e slug (ex: `lancamento-abril`)
- Configurar datas de aquecimento, carrinho e fechamento
- Na aba Grupos: adicionar os grupos com seus IDs do WhatsApp
- Clicar em "🔗 Atualizar link" para cada grupo buscar o link de convite

### 3. Divulgar o link único
O link gerado tem o formato:
```
https://seuodoo.com/wl/join/<token>
```
Esse link distribui automaticamente os leads entre os grupos
conforme vão enchendo.

### 4. Acompanhar pelo Discuss
- Cada grupo aparece como um canal no Discuss
- Mensagens chegam em tempo real via webhook
- Você responde pelo Discuss — a resposta vai para o WhatsApp

---

## Fluxo completo

```
Lead clica no link único
         ↓
Odoo identifica o próximo grupo disponível
         ↓
Redireciona para o link de convite do grupo
         ↓
Lead entra no grupo do WhatsApp
         ↓
Evolution API notifica o Odoo via webhook
         ↓
Lead é registrado no sistema
Mensagem aparece no Discuss
         ↓
Você responde pelo Discuss
         ↓
Resposta vai para o WhatsApp
```

---

## Estrutura do módulo

```
whatsapp_mkt/
├── models/
│   ├── wl_config.py      # Configurações + Evolution API
│   ├── wl_launch.py      # Lançamentos + agendamento de fases
│   ├── wl_group.py       # Grupos + integração Evolution + Discuss
│   └── wl_lead.py        # Leads/membros dos grupos
├── controllers/
│   ├── wl_redirect.py    # Link único de redirecionamento
│   └── wl_webhook.py     # Recebe eventos da Evolution API
├── wizards/
│   └── wl_broadcast_wizard.py  # Enviar mensagem para grupo(s)
├── views/                # Todas as telas Odoo
└── data/
    └── cron_jobs.xml     # Cron de verificação de agendamento
```

---

## Preparado para Fase 2

Campos já criados nos modelos:
- `wl.lead.partner_id` → integração CRM
- `wl.launch` → campo `sale_platform` comentado (Hotmart/Monetizze)
- `models/__init__.py` → imports comentados para `wl_message_sequence` e `wl_keyword`

Para ativar Fase 2: descomente os imports e crie os models.
