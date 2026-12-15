# Payment Provider: Asaas (Odoo 19)

Integração completa com a API v3 do [Asaas](https://docs.asaas.com).

## Funcionalidades
- Cobranças avulsas: **Boleto, PIX, Cartão de Crédito** ou **UNDEFINED** (cliente escolhe)
- **Parcelamento** (`installmentCount` + `installmentValue`)
- **Estornos** totais e parciais (`/payments/{id}/refund`)
- **Links de Pagamento** (avulso, recorrente e parcelado)
- **QR Code PIX** carregado automaticamente
- **Webhooks** com token de autenticação
- **Cron** de polling como fallback (15min) caso webhook falhe
- Alternância **Sandbox / Produção**
- Sincronização de clientes (`res.partner` ↔ `customers`)
- Botão "Gerar Cobrança Asaas" em **faturas** (`account.move`)

## Instalação
1. Copie a pasta `payment_asaas` para `addons/` do seu Odoo 19.
2. Reinicie o servidor com `-u all` ou atualize a lista de apps.
3. Apps → busque "Asaas" → Instalar.

## Configuração
1. Vá em **Faturamento → Configuração → Provedores de Pagamento → Asaas**.
2. Selecione **Sandbox** ou **Produção**.
3. Cole sua **chave de API** (gerada no painel Asaas em *Integrações*).
4. Clique em **Gerar token** e em **Registrar Webhook na Asaas**.
5. Mude o estado para **Habilitado** (ou Teste).

## Uso

### Cobrança a partir de uma fatura
Em qualquer fatura de cliente confirmada, clique em **Gerar Cobrança Asaas**, escolha forma e parcelas.

### Link de Pagamento
Menu **Asaas → Links de Pagamento → Novo**, configure e clique em **Publicar no Asaas**.

### Estorno
Abra a cobrança em **Asaas → Cobranças**, clique em **Estornar** e escolha total ou parcial.

### Webhook
URL exposta automaticamente em: `https://SEU_DOMINIO/payment/asaas/webhook`
A autenticação usa o cabeçalho `asaas-access-token` validado contra o token armazenado no provider.

## Endpoints Asaas usados
- `POST /v3/customers`, `GET /v3/customers?cpfCnpj=`
- `POST /v3/payments`, `GET /v3/payments/{id}`, `DELETE /v3/payments/{id}`
- `POST /v3/payments/{id}/refund`
- `GET /v3/payments/{id}/pixQrCode`
- `POST /v3/paymentLinks`, `DELETE /v3/paymentLinks/{id}`
- `POST /v3/webhooks`

## Limitações
- Apenas BRL.
- Pagamento via cartão usa fatura hospedada do Asaas (redirect). Não há tokenização local.
- Não cobre split de pagamento, antecipação nem subcontas (extensível).
