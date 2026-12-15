# -*- coding: utf-8 -*-
"""Fila e registro dos eventos enviados pelo servidor.

O envio acontece DEPOIS da transação, por uma rotina acionada na hora:
o checkout nunca espera a resposta do Meta, e um Meta fora do ar não
trava uma venda. Falhou? Nova tentativa, com intervalo crescente.
O registro fica para diagnóstico e é limpo sozinho.
"""
import json
import logging
import time
from datetime import timedelta

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import normalizacao as norm

_logger = logging.getLogger(__name__)

TENTATIVAS = 5
#: Só estes acionam o envio NA HORA. Visitas e engajamento seguem na
#: rodada de cada minuto — acionar por PageView criaria um registro de
#: acionamento por visita de página.
URGENTES = {"Purchase", "Lead", "CompleteRegistration", "InitiateCheckout",
            "AddPaymentInfo", "AddToCart", "Contact", "Schedule",
            "PaymentPending", "PaymentFailed"}
LIMPEZA_LOTE = 20000
LOTE_META = 500          # o Meta aceita até 1000 por chamada
ESPERA = [1, 5, 15, 60, 240]   # minutos entre tentativas


class GzTrackingEvent(models.Model):
    _name = "gz.tracking.event"
    _description = "Rastreamento: evento enviado pelo servidor"
    _order = "id desc"
    _rec_name = "name"

    website_id = fields.Many2one("website", required=True, index=True,
                                 ondelete="cascade", string="Site")
    name = fields.Char("Evento", required=True, index=True)
    event_id = fields.Char("ID do evento", index=True)
    destino = fields.Selection([("meta", "Meta (API de Conversões)"),
                                ("ga4", "GA4 (Measurement Protocol)")],
                               required=True, index=True)
    estado = fields.Selection([("pendente", "Pendente"), ("enviado", "Enviado"),
                               ("erro", "Erro"), ("descartado", "Descartado")],
                              default="pendente", required=True, index=True)
    # Leva o IP e o navegador do visitante: só o administrador lê.
    payload = fields.Json("Conteúdo", groups="base.group_system")
    resposta = fields.Text("Resposta")
    tentativas = fields.Integer(default=0)
    proxima_tentativa = fields.Datetime(index=True)
    enviado_em = fields.Datetime("Enviado em")
    origem = fields.Char("Origem", help="Registro que gerou o evento.")
    valor = fields.Float("Valor", help="Para leitura rápida: o valor da conversão.")
    payload_texto = fields.Text("Conteúdo enviado", compute="_compute_payload_texto",
                                groups="base.group_system")

    def _compute_payload_texto(self):
        for rec in self.sudo():
            rec.payload_texto = json.dumps(rec.payload or {}, indent=2, ensure_ascii=False)

    _create_date_idx = models.Index("(create_date)")
    _event_destino_unico = models.UniqueIndex(
        "(event_id, destino, website_id) WHERE event_id IS NOT NULL",
        "Este evento já está na fila para este destino.")

    # ── Enfileirar ────────────────────────────────────────────────────
    @api.model
    def _gz_ja_existe(self, website, event_id, destino):
        return bool(event_id) and bool(self.search_count([
            ("website_id", "=", website.id), ("event_id", "=", event_id),
            ("destino", "=", destino)], limit=1))

    @api.model
    def _gz_enfileirar_meta(self, website, nome, event_id, custom, dados, url, origem,
                            acao="website", quando=None):
        if self._gz_ja_existe(website, event_id, "meta"):
            return self.browse()
        corpo = {
            "event_name": nome,
            "event_time": int(quando or time.time()),
            "event_id": event_id,
            "action_source": acao,
            "user_data": norm.dados_cliente_meta(dados) if website.gz_trk_meta_correspondencia
            else {k: v for k, v in norm.dados_cliente_meta(dados).items()
                  if k in ("client_ip_address", "client_user_agent", "fbp", "fbc")},
        }
        if dados.get("lead_id"):
            corpo["user_data"]["lead_id"] = dados["lead_id"]   # formulário de anúncio do Meta
        if url and acao == "website":
            corpo["event_source_url"] = url
        if custom:
            corpo["custom_data"] = custom
        registro = self.create({
            "website_id": website.id, "name": nome, "event_id": event_id,
            "destino": "meta", "payload": corpo, "origem": origem,
            "valor": (custom or {}).get("value") or 0.0,
        })
        if nome in URGENTES:
            self._gz_acionar()
        return registro

    @api.model
    def _gz_enfileirar_ga4(self, website, nome, event_id, params, client_id, origem):
        if self._gz_ja_existe(website, event_id, "ga4"):
            return self.browse()
        corpo = {
            # Sem o cookie _ga (bloqueado), um id próprio: a compra entra,
            # só não se liga à sessão do navegador.
            "client_id": client_id or "gz.%s" % (event_id or ""),
            "events": [{"name": "purchase", "params": dict(params or {})}],
        }
        registro = self.create({
            "website_id": website.id, "name": nome, "event_id": event_id,
            "destino": "ga4", "payload": corpo, "origem": origem,
            "valor": (params or {}).get("value") or 0.0,
        })
        if nome in URGENTES:
            self._gz_acionar()
        return registro

    @api.model
    def _gz_acionar(self):
        cron = self.env.ref("gz_tracking.cron_gz_tracking_enviar", raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    # ── Enviar ────────────────────────────────────────────────────────
    @api.model
    def _cron_enviar(self):
        agora = fields.Datetime.now()
        pendentes = self.search([
            ("estado", "in", ("pendente", "erro")),
            ("tentativas", "<", TENTATIVAS),
            "|", ("proxima_tentativa", "=", False), ("proxima_tentativa", "<=", agora),
        ], order="id", limit=2000)
        for (website, destino) in {(e.website_id, e.destino) for e in pendentes}:
            grupo = pendentes.filtered(lambda e: e.website_id == website and e.destino == destino)
            # Um ponto de salvamento por grupo: um defeito ao enviar os
            # eventos de um site não aborta os dos outros.
            try:
                with self.env.cr.savepoint():
                    if destino == "meta":
                        for i in range(0, len(grupo), LOTE_META):
                            grupo[i:i + LOTE_META]._gz_enviar_meta()
                    else:
                        for evento in grupo:
                            evento._gz_enviar_ga4()
            except Exception as erro:  # noqa: BLE001
                _logger.exception("gz_tracking: falha ao enviar %s de %s", destino, website.name)
                grupo._gz_registrar(False, "Falha no Odoo ao enviar: %s: %s"
                                    % (type(erro).__name__, str(erro)[:500]))
        return True

    def _gz_registrar(self, ok, resposta):
        agora = fields.Datetime.now()
        for evento in self:
            if ok:
                evento.write({"estado": "enviado", "enviado_em": agora,
                              "resposta": resposta[:2000], "tentativas": evento.tentativas + 1})
            else:
                tent = evento.tentativas + 1
                evento.write({
                    "estado": "erro" if tent < TENTATIVAS else "descartado",
                    "tentativas": tent, "resposta": resposta[:2000],
                    "proxima_tentativa": agora + timedelta(minutes=ESPERA[min(tent, len(ESPERA)) - 1]),
                })

    def _gz_enviar_meta(self):
        self = self.sudo()  # o conteúdo é restrito ao administrador
        website = self[:1].website_id
        if not website._gz_trk_meta_capi_ok():
            self._gz_registrar(False, "Rastreamento ou API de Conversões desligados neste site.")
            return
        url = "https://graph.facebook.com/%s/%s/events" % (
            (website.gz_trk_meta_api_versao or "v23.0").strip(),
            website.gz_trk_meta_pixel_id.strip())
        corpo = {"data": [e.payload for e in self],
                 "access_token": website.gz_trk_meta_token.strip()}
        if website.gz_trk_meta_test_code:
            corpo["test_event_code"] = website.gz_trk_meta_test_code.strip()
        recusa = False
        try:
            resp = requests.post(url, json=corpo, timeout=15)
            texto = resp.text
            ok = resp.ok and json.loads(texto or "{}").get("events_received") is not None
            recusa = 400 <= resp.status_code < 500
        except Exception as erro:  # noqa: BLE001 — rede: registra e tenta de novo
            ok, texto = False, "%s: %s" % (type(erro).__name__, erro)
        if not ok and recusa and len(self) > 1:
            # O Meta recusa o LOTE inteiro por um evento inválido. Sem isto,
            # centenas de eventos bons seriam descartados junto com ele.
            for evento in self:
                evento._gz_enviar_meta()
            return
        if not ok:
            _logger.warning("gz_tracking: Meta recusou %s evento(s): %s", len(self), texto[:300])
        self._gz_registrar(ok, texto or "")

    def _gz_enviar_ga4(self):
        self.ensure_one()
        self = self.sudo()  # o conteúdo é restrito ao administrador
        website = self.website_id
        if not website._gz_trk_ga4_mp_ok():
            self._gz_registrar(False, "GA4 pelo servidor não configurado neste site.")
            return
        url = ("https://www.google-analytics.com/mp/collect?measurement_id=%s&api_secret=%s"
               % (website.gz_trk_ga4_id.strip(), website.gz_trk_ga4_api_secret.strip()))
        try:
            resp = requests.post(url, json=self.payload, timeout=15)
            # O endpoint responde 2xx mesmo com evento inválido; o de
            # validação é usado no teste das configurações.
            ok, texto = resp.status_code < 300, "HTTP %s" % resp.status_code
        except Exception as erro:  # noqa: BLE001
            ok, texto = False, "%s: %s" % (type(erro).__name__, erro)
        self._gz_registrar(ok, texto)

    def action_reenviar(self):
        self.filtered(lambda e: e.estado in ("erro", "descartado")).write(
            {"estado": "pendente", "tentativas": 0, "proxima_tentativa": False})
        self._gz_acionar()

    # ── Limpeza ───────────────────────────────────────────────────────
    @api.model
    def _cron_limpar(self):
        # Em lotes: numa base grande, apagar tudo de uma vez numa madrugada
        # trava. O que sobrar sai na próxima rodada.
        agora = fields.Datetime.now()
        self.search([("name", "=", "PageView"), ("estado", "=", "enviado"),
                     ("create_date", "<", agora - timedelta(days=7))],
                    limit=LIMPEZA_LOTE).unlink()
        self.search([("create_date", "<", agora - timedelta(days=60))],
                    limit=LIMPEZA_LOTE).unlink()
        return True

    # ── Teste de conexão ──────────────────────────────────────────────
    @api.model
    def _gz_testar_meta(self, website):
        """Envia UM evento de teste, na hora, e devolve a resposta do Meta."""
        website = website.sudo()
        if not (website.gz_trk_meta_pixel_id and website.gz_trk_meta_token):
            raise UserError(_("Preencha o ID do Pixel e o token da API de Conversões."))
        if not website.gz_trk_meta_test_code:
            raise UserError(_("Preencha o código de teste (Gerenciador de Eventos → "
                              "Testar eventos) para o evento de teste não entrar "
                              "nos relatórios."))
        url = "https://graph.facebook.com/%s/%s/events" % (
            (website.gz_trk_meta_api_versao or "v23.0").strip(), website.gz_trk_meta_pixel_id.strip())
        corpo = {"data": [{"event_name": "PageView", "event_time": int(time.time()),
                           "event_id": "teste.%s" % int(time.time()),
                           "action_source": "website",
                           "event_source_url": website.domain or "",
                           "user_data": {"client_ip_address": "127.0.0.1",
                                         "client_user_agent": "gz_tracking/teste"}}],
                 "access_token": website.gz_trk_meta_token.strip(),
                 "test_event_code": website.gz_trk_meta_test_code.strip()}
        try:
            resp = requests.post(url, json=corpo, timeout=15)
        except Exception as erro:  # noqa: BLE001
            return False, "%s: %s" % (type(erro).__name__, erro)
        return resp.ok, resp.text[:1000]


class GzTrackingEventResumo(models.Model):
    _inherit = "gz.tracking.event"

    @api.model
    def _gz_resumo(self, website):
        """Linha de saúde para as Configurações: últimas 24 horas."""
        desde = fields.Datetime.now() - timedelta(hours=24)
        grupos = {estado: n for estado, n in self._read_group(
            [("website_id", "=", website.id), ("create_date", ">=", desde)],
            ["estado"], ["__count"])}
        enviados = grupos.get("enviado", 0)
        erros = grupos.get("erro", 0) + grupos.get("descartado", 0)
        pendentes = grupos.get("pendente", 0)
        if not (enviados or erros or pendentes):
            return _("Nenhum evento pelo servidor nas últimas 24 h.")
        return _("Últimas 24 h: %(e)s enviados, %(p)s na fila, %(x)s com erro.") % {
            "e": enviados, "p": pendentes, "x": erros}
