# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Configurações consolidadas do Whats MKT — único ponto de configuração
# do módulo. Reúne: escolha de provedor (Evolution ou Meta), credenciais
# de cada um, e comportamento de envio (intervalo anti-bloqueio, tamanho
# de lote). Nada de configuração fica solto em outras telas.

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .wl_consent import PALAVRAS_SAIDA_PADRAO, RESPOSTA_OPT_OUT_PADRAO
from .wl_provider import (DISJUNTOR_MIN_PADRAO, MODO_RESTRITO, MODOS_ENVIO, PARAM_DISJUNTOR_MIN,
                          PARAM_MODO_ENVIO, get_provider)

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    # ── Escolha de provedor ──────────────────────────────────────────
    wl_provider_type = fields.Selection(
        selection=[
            ("evolution", "Evolution API (self-hosted)"),
            ("meta", "Meta Cloud API (oficial)"),
        ],
        string="Provedor de envio",
        config_parameter="wl.provider_type",
        default="evolution",
    )

    # ── Evolution API ────────────────────────────────────────────────
    evolution_api_url = fields.Char(
        string="URL da Evolution API",
        config_parameter="wl.evolution_url",
        help="Ex: http://localhost:8080 ou https://evolution.seudominio.com",
    )
    evolution_api_key = fields.Char(
        string="API Key da Evolution",
        config_parameter="wl.evolution_key",
    )
    evolution_instance = fields.Char(
        string="Nome da instância",
        config_parameter="wl.evolution_instance",
        help="Nome da instância criada na Evolution API",
    )
    evolution_instance_id = fields.Char(
        string="ID da instância (UUID)",
        config_parameter="wl.evolution_instance_id",
    )
    evolution_callback_url = fields.Char(
        string="URL de callback (Odoo → Evolution)",
        config_parameter="wl.evolution_callback_url",
        help="URL que a Evolution API usará para enviar eventos ao Odoo. "
             "Em Docker local (Windows/Mac): http://host.docker.internal:8069",
    )
    evolution_webhook_secret = fields.Char(
        string="Token secreto do webhook",
        config_parameter="wl.webhook_secret",
        help="Gerado automaticamente. Protege o endpoint que recebe "
             "eventos da Evolution API contra requisições forjadas. "
             "Ao mudar, clique em '+ Criar Instância' de novo (ou "
             "reconfigure o webhook) para que a Evolution use o token novo.",
    )

    # ── Meta Cloud API ───────────────────────────────────────────────
    meta_access_token = fields.Char(
        string="Token de Acesso (Meta)",
        config_parameter="wl.meta_access_token",
        help="Token permanente do app criado no Meta for Developers.",
    )
    meta_phone_number_id = fields.Char(
        string="Phone Number ID",
        config_parameter="wl.meta_phone_number_id",
        help="ID do número de telefone cadastrado no WhatsApp Business Platform.",
    )
    meta_business_account_id = fields.Char(
        string="Business Account ID (WABA)",
        config_parameter="wl.meta_business_account_id",
    )

    # ── Webhook da Meta ──────────────────────────────────────────────
    #
    # Sem estes dois, a API oficial funcionava só de saída: opt-out do
    # cliente nunca chegava, a janela de 24h não era atualizada (o
    # sistema gastava template onde poderia mandar texto livre) e o
    # status de entrega nunca voltava.
    #
    # URL a cadastrar no painel do app:
    #     https://SEU_DOMINIO/wl/webhook/meta
    meta_verify_token = fields.Char(
        string="Verify Token do webhook",
        config_parameter="wl.meta_verify_token",
        help="Texto qualquer, escolhido por você. A Meta o devolve no "
             "handshake de verificação ao salvar a URL do webhook — os "
             "dois precisam coincidir.",
    )
    meta_app_secret = fields.Char(
        string="App Secret",
        config_parameter="wl.meta_app_secret",
        help="Assina cada requisição com HMAC-SHA256. Sem ele, quem "
             "descobrir a URL do webhook pode registrar opt-out de "
             "terceiros ou forjar status de entrega.\n\n"
             "Encontrado em Configurações do App no painel da Meta.",
    )
    meta_api_version = fields.Char(
        string="Versão da API",
        config_parameter="wl.meta_api_version",
        default="v20.0",
    )
    meta_webhook_verify_token = fields.Char(
        string="Token de verificação do Webhook",
        config_parameter="wl.meta_webhook_verify_token",
        help="Definido por você; usado pela Meta para validar o webhook "
             "no momento do cadastro no painel de desenvolvedores.",
    )

    # ── Comportamento de envio (anti-bloqueio) ──────────────────────
    wl_send_delay_seconds = fields.Integer(
        string="Intervalo entre mensagens (segundos)",
        config_parameter="wl.send_delay_seconds",
        default=3,
        help="Tempo de espera entre cada mensagem de uma campanha em massa. "
             "Valores muito baixos aumentam o risco de bloqueio da conta "
             "pelo WhatsApp.",
    )
    wl_max_retries = fields.Integer(
        string="Tentativas em caso de falha",
        config_parameter="wl.max_retries",
        default=2,
    )
    # ── Modo de envio (FW1, 22/10/2026) ─────────────────────────────
    gz_whatsapp_modo_envio = fields.Selection(
        MODOS_ENVIO,
        string="Envios de WhatsApp",
        config_parameter=PARAM_MODO_ENVIO,
        default=MODO_RESTRITO,
        required=True,
        help="Vale para as cinco empresas (o número é um só).\n\n"
             "Normal: o sistema envia tudo o que está configurado — lembretes, avisos, "
             "campanhas, sequências, respostas automáticas e os envios manuais.\n\n"
             "Restrito: só saem o CÓDIGO de validação da assinatura (os 6 números que a pessoa "
             "pede na tela, e o código de acesso) e os envios MANUAIS — quando alguém da equipe "
             "clica em Enviar ou Reenviar. Nada de lembretes, avisos automáticos, campanhas ou "
             "rotinas programadas: elas continuam rodando, mas não mandam WhatsApp, e o que não "
             "saiu fica registrado como \"Não enviado — WhatsApp em modo restrito\". Os "
             "e-mails continuam normais.\n\n"
             "Ao voltar para Normal, o que ficou retido NÃO sai de uma vez (isso bloquearia o "
             "número de novo): continua como não enviado e pode ser reenviado à mão.",
    )
    # ── Disjuntor do código (FW2, 22/10/2026) ───────────────────────
    gz_whatsapp_disjuntor_minutos = fields.Integer(
        string="WhatsApp indisponível por (minutos)",
        config_parameter=PARAM_DISJUNTOR_MIN,
        default=DISJUNTOR_MIN_PADRAO,
        help="Quando o envio do CÓDIGO de validação falha por conexão (o WhatsApp não respondeu "
             "em 5 segundos, deu erro no servidor ou a instância está desconectada), o sistema "
             "considera o WhatsApp indisponível por estes minutos e nem tenta: o código vai pelo "
             "e-mail (que sai sempre, primeiro) e a pessoa segue. Mínimo 1; vazio = 5.",
    )
    wl_test_mode = fields.Boolean(
        string="Modo teste",
        config_parameter="wl.test_mode",
        help="Ligado: TODA mensagem de WhatsApp do sistema (clínica, "
             "assinatura, CRM, RH, campanhas) vai para o número de teste, "
             "com o destino real no início. Desligado: as mensagens vão "
             "para as pessoas de verdade.",
    )
    wl_test_phone = fields.Char(
        string="Número para envio de teste",
        config_parameter="wl.test_phone",
        help="Número (com DDI, ex: 5548999998888) para onde o botão "
             "'Enviar Teste' das campanhas envia a mensagem de prova.",
    )
    wl_group_max_size = fields.Integer(
        string="Limite padrão por grupo",
        config_parameter="wl.group_max_size",
        default=1000,
        help="WhatsApp suporta até 1024 membros por grupo. Recomendado "
             "1000 para folga.",
    )
    wl_redirect_base_url = fields.Char(
        string="URL base para rastreamento de links",
        config_parameter="wl.redirect_base_url",
        help="Ex: https://seuodoo.com — usado para gerar os links curtos "
             "e rastreáveis dentro das mensagens de campanha. Deixe vazio "
             "para desativar o rastreamento de cliques.",
    )
    wl_batch_size = fields.Integer(
        string="Mensagens por lote",
        config_parameter="wl.batch_size",
        default=20,
        help="Quantas mensagens são enviadas de uma vez antes de pausar "
             "e deixar o restante para o próximo ciclo automático. Evita "
             "travar a tela e sobrecarregar o envio em campanhas grandes.",
    )
    wl_max_per_hour = fields.Integer(
        string="Limite de mensagens por hora",
        config_parameter="wl.max_per_hour",
        default=200,
        help="Teto de mensagens enviadas (somando todas as campanhas) "
             "por hora corrida. 0 = sem limite. Principal proteção contra "
             "bloqueio da conta pelo WhatsApp em campanhas grandes.",
    )

    # ── Compliance (opt-in / opt-out) ────────────────────────────────
    wl_require_opt_in = fields.Boolean(
        string="Exigir opt-in explícito para campanhas",
        help="Quando ativado, campanhas só enviam para números com "
             "consentimento explícito registrado (opt-in). Números sem "
             "registro de consentimento são ignorados. Recomendado para "
             "conformidade com a política da Meta e a LGPD.\n\n"
             "Vem LIGADO por padrão: disparar para quem nunca autorizou "
             "é o caminho mais rápido para bloqueios em massa e queda da "
             "conta. Desligue apenas com consciência do risco — por "
             "exemplo, ao migrar uma base cujo consentimento foi "
             "coletado fora do sistema.",
    )

    def get_values(self):
        # Conferência antes do sudo (onda a4): `get_values` é público no
        # Odoo e o `call_kw` não confere nada — só o `default_get` da tela
        # conferia. Quem não lê as Configurações não lê os parâmetros.
        self.check_access("read")
        res = super().get_values()
        res["wl_require_opt_in"] = self.env["ir.config_parameter"].sudo(
            ).get_param("wl.require_opt_in", "True") == "True"
        return res

    def set_values(self):
        # Explícito: desmarcar precisa gravar "False" — apagar o parâmetro
        # faria o leitor (ausente = exigir) e a tela voltarem a "ligado".
        # Conferência antes do sudo (onda a4): só quem grava as
        # Configurações (o `execute` do Odoo exige administrador).
        self.check_access("write")
        super().set_values()
        self.env["ir.config_parameter"].sudo().set_param(
            "wl.require_opt_in",
            "True" if self.wl_require_opt_in else "False")
    wl_opt_out_keywords = fields.Char(
        string="Palavras-chave de opt-out",
        config_parameter="wl.opt_out_keywords",
        default=PALAVRAS_SAIDA_PADRAO,
        help="Separadas por vírgula. Se uma mensagem recebida de até 60 "
             "caracteres tiver uma destas palavras (inteira, ignorando "
             "maiúsculas, acentos e pontuação), o número é marcado como "
             "opt-out: deixa de receber campanhas, convites e lembretes "
             "(régua da clínica, cobrança). Só as mensagens de um processo "
             "que a própria pessoa começou — o código e o andamento de um "
             "pedido do autoatendimento — continuam chegando.\n\n"
             "Não use CANCELAR nem REMOVER: são palavras da conversa de um "
             "pedido (\"quero cancelar\", \"remover meu filho\") e "
             "descadastrariam quem só queria falar do pedido.",
    )
    wl_opt_out_auto_reply = fields.Char(
        string="Resposta automática ao opt-out",
        config_parameter="wl.opt_out_auto_reply",
        default=RESPOSTA_OPT_OUT_PADRAO,
        help="Enviada a quem pede para sair. O opt-out vale para "
             "divulgação; avisos de um pedido ou atendimento que a pessoa "
             "já começou continuam — diga isso na resposta. Deixe vazio "
             "para não responder automaticamente.",
    )
    wl_auto_create_crm_lead = fields.Boolean(
        string="Criar lead no CRM para novos contatos",
        config_parameter="wl.auto_create_crm_lead",
        help="Quando alguém envia mensagem direta de um número que não "
             "está em nenhum contato nem registro do WhatsApp, cria "
             "automaticamente uma oportunidade no CRM (se o app CRM "
             "estiver instalado).",
    )

    # ── Ações — Evolution ────────────────────────────────────────────
    def action_test_connection(self):
        """Testa a conexão com o provedor atualmente selecionado
        (Evolution ou Meta), qualquer que ele seja."""
        self._wl_conferir_gestor()
        self.ensure_one()
        provider = get_provider(self.env)
        ok, message = provider.check_connection()
        return self._notify(
            "success" if ok else "warning",
            _("Conectado ✅") if ok else _("Atenção ⚠️"),
            message,
        )

    def action_create_evolution_instance(self):
        """Cria a instância na Evolution API."""
        self._wl_conferir_gestor()
        self.ensure_one()
        import requests

        ICP = self.env["ir.config_parameter"].sudo()
        url = ICP.get_param("wl.evolution_url", "").rstrip("/")
        key = ICP.get_param("wl.evolution_key", "")
        instance = ICP.get_param("wl.evolution_instance", "")

        if not all([url, key, instance]):
            raise UserError(_("Preencha URL, API Key e Nome da instância primeiro."))

        try:
            resp = requests.post(
                f"{url}/instance/create",
                headers={"apikey": key},
                json={
                    "instanceName": instance,
                    "integration": "WHATSAPP-BAILEYS",
                    "qrcode": True,
                },
                timeout=15,
            )
            result = resp.json() if resp.content else {}
        except Exception as exc:  # noqa: BLE001
            return self._notify("danger", _("Erro ao criar"), str(exc))

        if resp.status_code not in (200, 201):
            msg = result.get("response", {}).get("message", result.get("error", resp.text[:300]))
            if isinstance(msg, list):
                msg = "; ".join(msg)
            return self._notify("danger", _("Erro %s") % resp.status_code, str(msg))

        instance_id = result.get("instance", {}).get("id") or result.get("id") or ""
        if instance_id:
            ICP.set_param("wl.evolution_instance_id", instance_id)

        callback = ICP.get_param("wl.evolution_callback_url", "").rstrip("/")
        if callback:
            self._setup_evolution_webhook(url, key, instance, callback)

        qr_b64 = (result.get("qrcode", {}) or {}).get("base64") or result.get("base64") or ""
        if qr_b64:
            return self._open_qrcode_wizard(instance, qr_b64)

        return self._notify(
            "success", _("Instância Criada ✅"),
            _("Instância '%s' criada. Clique em 'Conectar / QR Code' para gerar o QR.") % instance,
        )

    def action_connect_whatsapp(self):
        """Busca o QR Code da instância Evolution e exibe para escanear."""
        self._wl_conferir_gestor()
        self.ensure_one()
        import requests

        ICP = self.env["ir.config_parameter"].sudo()
        url = ICP.get_param("wl.evolution_url", "").rstrip("/")
        key = ICP.get_param("wl.evolution_key", "")
        instance = ICP.get_param("wl.evolution_instance", "")

        if not all([url, key, instance]):
            raise UserError(_("Preencha URL, API Key e Nome da instância primeiro."))

        try:
            resp = requests.get(
                f"{url}/instance/connect/{instance}",
                headers={"apikey": key}, timeout=15,
            )
            data = resp.json() if resp.content else {}
        except Exception as exc:  # noqa: BLE001
            return self._notify("danger", _("Erro ao conectar"), str(exc))

        raw_b64 = data.get("base64", "")
        if resp.status_code == 200 and raw_b64:
            return self._open_qrcode_wizard(instance, raw_b64)

        msg = data.get("message") or data.get("error") or str(data)[:200]
        return self._notify("warning", _("Evolution API"), str(msg))

    def action_disconnect_whatsapp(self):
        """Desconecta a sessão WhatsApp da instância Evolution (logout)."""
        self._wl_conferir_gestor()
        self.ensure_one()
        import requests

        ICP = self.env["ir.config_parameter"].sudo()
        url = ICP.get_param("wl.evolution_url", "").rstrip("/")
        key = ICP.get_param("wl.evolution_key", "")
        instance = ICP.get_param("wl.evolution_instance", "")

        if not all([url, key, instance]):
            return self._notify("warning", _("Aviso"), _("Configure a Evolution API antes."))

        try:
            resp = requests.delete(
                f"{url}/instance/logout/{instance}",
                headers={"apikey": key}, timeout=10,
            )
            if resp.status_code in (200, 201):
                return self._notify("success", _("Desconectado"),
                                     _("Instância '%s' desconectada.") % instance)
            return self._notify("warning", _("Aviso"),
                                 f"Resposta inesperada ({resp.status_code}).")
        except Exception as exc:  # noqa: BLE001
            return self._notify("danger", _("Erro"), str(exc))

    def _wl_conferir_gestor(self):
        """Os botões da tela usam a URL e a chave da Evolution lidas em
        ``sudo``: só quem pode gravar as Configurações (ACL de
        ``res.config.settings`` = ``base.group_system``).

        Onda a4 (16/10/2026): o ``call_button`` do Odoo 19 não confere
        acesso aos ids — qualquer usuário, até portal, chamava
        ``action_disconnect_whatsapp`` com um id qualquer e desconectava o
        WhatsApp da clínica."""
        self.check_access("write")

    def _open_qrcode_wizard(self, instance, raw_b64):
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        wizard = self.env["wl.qrcode.wizard"].create({
            "instance_name": instance,
            "qr_image": raw_b64,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("QR Code — %s") % instance,
            "res_model": "wl.qrcode.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def _setup_evolution_webhook(self, url, key, instance, callback_url):
        """Configura o webhook da instância para apontar ao Odoo, com
        token secreto embutido na URL — protege contra requisições
        forjadas (qualquer um que descubra a URL sem o token é rejeitado)."""
        import requests
        import secrets

        ICP = self.env["ir.config_parameter"].sudo()
        token = ICP.get_param("wl.webhook_secret", "")
        if not token:
            token = secrets.token_urlsafe(24)
            ICP.set_param("wl.webhook_secret", token)

        webhook_url = f"{callback_url}/wl/webhook/evolution?token={token}"
        try:
            resp = requests.post(
                f"{url}/webhook/set/{instance}",
                headers={"apikey": key},
                json={
                    "webhook": {
                        "enabled": True,
                        "url": webhook_url,
                        "byEvents": False,
                        "base64": False,
                        "events": [
                            "MESSAGES_UPSERT",
                            "MESSAGES_UPDATE",
                            "GROUP_PARTICIPANTS_UPDATE",
                            "CONNECTION_UPDATE",
                            "QRCODE_UPDATED",
                        ],
                    }
                },
                timeout=10,
            )
            if resp.status_code in (200, 201):
                _logger.info("Whats MKT: webhook configurado → %s", webhook_url)
            else:
                _logger.warning(
                    "Whats MKT: falha ao configurar webhook (%s): %s",
                    resp.status_code, resp.text[:200],
                )
        except Exception as exc:  # noqa: BLE001 — não bloqueia o fluxo principal
            _logger.warning("Whats MKT: erro ao configurar webhook: %s", str(exc))

    def _notify(self, type_, title, message):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": title, "message": message, "type": type_},
        }
