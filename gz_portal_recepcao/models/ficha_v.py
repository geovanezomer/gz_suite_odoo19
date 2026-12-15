# -*- coding: utf-8 -*-
"""Obra 0811, L3 (ficha): os DADOS novos da ficha (conferência e andamento), fora de `_gz_ficha`.

`_gz_versao` (models/acoes.py) faz o hash do dict de `_gz_ficha`: nada novo entra nele (mudaria a versão
que o Aprovar confere). Tudo vai no gancho `_gz_ficha_extra(pedido)` (models/ganchos_visual.py), que a
ficha recebe em `extra`. Outros lotes somam chaves com `_inherit` + `super()` (ex.: `reenviar_bloqueio`,
o texto que desliga o "Reenviar", item 13).

Chaves deste lote:
- `prazo`  {tom, titulo, texto} — só na conferência (o prazo da equipe).
- `espera` {ha, parado48, situacao, motivo, lembrete} — só no andamento ("Esperando o associado");
  `motivo` vazio no devolvido (V5: repetia o Andamento e o Histórico).
- `tempo`  [{titulo, quando, marca}] — a linha do tempo, só com o que EXISTE (ausente = some).
- `email`, `email_sem`, `reenvio`, `papel`, `reenviar_bloqueio` (item 13: número marcado como errado).
Nenhum dígito da UC sai daqui (item 1/O1)."""
from datetime import timedelta

import pytz

from odoo import api, fields, models

from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro, texto_seguro
from odoo.addons.gz_clinica_adesao.models.mensagens import MOMENTOS

from .consultas import _parado_48h, ha_quanto

#: a linha do tempo mostra os últimos N fatos (o pendente conta à parte)
TEMPO_MAXIMO = 10
#: mensagens que não são "do andamento" (o código é do associado, não vai para a equipe)
MOMENTOS_FORA = ("codigo", "codigo_edicao")


class GzRecepcaoConsultaFichaV(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_ficha_extra(self, pedido):
        extra = dict(super()._gz_ficha_extra(pedido) or {})
        agora = fields.Datetime.now()
        conferir = bool(pedido.filtered_domain(self._gz_dominio_aba(
            pedido.sudo().company_id, "conferir")))
        registro = pedido.sudo()
        titular = registro.titular_id
        if conferir:
            extra["prazo"] = self._gz_fv_prazo(pedido, agora)
        else:
            extra["espera"] = self._gz_fv_espera(pedido, agora)
            extra["tempo"] = self._gz_fv_tempo(pedido)
        extra["email"] = texto_seguro(registro.t_email or titular.email or "", 200, dados=False)
        extra["email_sem"] = "" if extra["email"] else texto_seguro(
            registro.t_sem_email_motivo or "", 200, dados=False)
        extra["reenvio"] = self.env["gz.recepcao.acao"]._gz_tipo_reenvio(pedido) or ""
        extra["papel"] = pedido._gz_rc_aguarda_papel()
        extra["plano_b"] = pedido._gz_rc_plano_b()     # 13/11: o link não chegou
        # item 13 (R-SEG): o número marcado como errado não recebe reenvio (`_gz_reenviar_agora`
        # recusa) — o botão já vem desligado, com o porquê; o "Atualizar contato" é do slot
        if not extra.get("reenviar_bloqueio") and pedido._gz_numero_bloqueado():
            extra["reenviar_bloqueio"] = "Número marcado como errado: atualize o contato para reenviar."
        return extra

    # ── prazo (conferência) ─────────────────────────────────────────────
    @api.model
    def _gz_fv_prazo(self, pedido, agora):
        """O aviso do prazo da equipe: vencido (perigo), vence hoje (alerta) ou "Conferir {quando}"
        (info). Mesma conta de `_gz_quando_confere` (fuso da UNIDADE, minuto para cima)."""
        registro = pedido.sudo()
        prazo = registro.prazo_em
        if not prazo and registro.estado == "pendente" and registro.enviada_em:
            prazo = registro._gz_prazo(registro.enviada_em)
        if registro.atrasada or (prazo and prazo <= agora):
            return {"tom": "perigo", "titulo": "Prazo vencido.", "texto": "Confira o quanto antes."}
        if not prazo:
            return {}
        if prazo.second or prazo.microsecond:
            prazo = prazo.replace(second=0, microsecond=0) + timedelta(minutes=1)
        empresa = pedido._gz_empresa()
        local = pytz.utc.localize(prazo).astimezone(empresa._gz_fuso())
        if local.date() == empresa._gz_hoje():
            hora = ("%dh%02d" % (local.hour, local.minute)).replace("h00", "h")
            return {"tom": "alerta", "titulo": "Vence hoje às %s." % hora, "texto": ""}
        return {"tom": "info", "titulo": "Conferir %s." % pedido._gz_quando_confere(agora),
                "texto": ""}

    # ── espera (andamento) ──────────────────────────────────────────────
    @api.model
    def _gz_fv_espera(self, pedido, agora):
        """O mesmo da linha do "Esperando" (`_gz_linha_esperando`): há quanto, a situação, o próximo
        lembrete (ou por que não há)."""
        parado = pedido._gz_parado_movimentacao()
        if pedido._gz_rc_aguarda_papel():
            from .termo_papel import SELO_PAPEL
            return {"ha": ha_quanto(parado, agora), "parado48": _parado_48h(parado, agora),
                    "situacao": SELO_PAPEL, "motivo": "",
                    "lembrete": "Sem lembretes: a pessoa não deu celular nem e-mail"}
        filtro, motivo = self._gz_situacao_esperando(pedido)
        if pedido.gz_rc_devolvido_em or pedido.sudo().termo_alerta in ("recusado", "vencido"):
            # V5 (dono, 10/11): sem aviso que repete outro da mesma tela — o "Devolvido para corrigir
            # e assinar de novo: …" repetia o Andamento ("Devolvido para corrigir: …") e o Histórico;
            # o "Recusou o termo"/"O prazo para assinar venceu" repetia o "Atenção: …" logo abaixo
            # (`_gz_alertas`). A faixa fica com o tempo e o lembrete. A linha da fila "Esperando"
            # (`_gz_linha_esperando`) continua com o motivo (lá ele é a única explicação).
            motivo = ""
        documentos = filtro in ("Documentos", "Vai trazer na recepção")
        espera = {"ha": ha_quanto(parado, agora), "parado48": _parado_48h(parado, agora),
                  "situacao": filtro, "motivo": texto_seguro(motivo, 300, dados=False),
                  "lembrete": self._gz_proximo_lembrete(pedido, documentos, agora)}
        espera.update(self._gz_fv_link(pedido, agora))
        return espera

    @api.model
    def _gz_fv_link(self, pedido, agora):
        """V3 (mockup "espera"): quando o termo que falta assinar saiu e até quando o link vale — os
        campos que o gz_sign já grava (`link_enviado_em`, `token_expira`) dos signatários que ainda
        não assinaram. Sem dado, a chave vem vazia (a tela não mostra)."""
        pendentes = pedido.sudo()._gz_termos().filtered(lambda t: t.estado != "assinado")
        assinantes = pendentes.mapped("request_id.signatario_ids").filtered(
            lambda s: not s.data_assinatura)
        enviados = [s.link_enviado_em for s in assinantes if s.link_enviado_em]
        validades = [s.token_expira for s in assinantes if s.token_expira and s.token_expira > agora]
        return {
            "enviado": pedido._gz_hora_local(min(enviados), "%d/%m às %H:%M") if enviados else "",
            "validade": pedido._gz_hora_local(max(validades), "%d/%m") if validades else "",
        }

    # ── linha do tempo (andamento) ──────────────────────────────────────
    @api.model
    def _gz_fv_tempo(self, pedido):
        """Do pedido à assinatura, só com o que existe, em ordem; o último item é o que falta
        ("aguardando"). Não usa `identificada_em` (o balcão grava sem código)."""
        registro = pedido.sudo()
        fatos = []

        def fato(momento, titulo, marca="gz-mk-ok"):
            if momento:
                fatos.append((fields.Datetime.to_datetime(momento), titulo, marca))

        if registro.gz_rc_preenchido and registro.gz_rc_preenchido_por_id:
            criado = "Pedido criado no balcão por %s" % primeiro_nome_seguro(
                registro.gz_rc_preenchido_por_id.name or "")
        elif registro.website_id or registro.pagina or registro.convite_id:
            criado = "Pedido feito pelo site"
        else:
            criado = "Pedido criado"
        fato(registro.create_date, criado)
        termos = registro._gz_termos()
        for termo in termos:
            assinantes = termo.request_id.signatario_ids
            enviados = [s.link_enviado_em for s in assinantes if s.link_enviado_em]
            fato(min(enviados) if enviados else False, "Termo enviado para assinar")
            abertos = [s.aberto_em for s in assinantes if s.aberto_em]
            fato(min(abertos) if abertos else False, "Abriu o link para assinar")
            if termo.data_assinatura:
                fato(termo.data_assinatura, "Termo assinado em papel"
                     if termo.assinatura_meio == "papel" else "Termo assinado")
        for envio in registro.envio_ids.filtered(
                lambda e: e.destinatario == "solicitante" and e.momento not in MOMENTOS_FORA):
            rotulo = MOMENTOS.get(envio.momento, {}).get("rotulo") or ""
            if envio.estado == "enviado":
                fato(envio.enviado_em, "Mensagem enviada: %s" % rotulo)
            elif envio.estado == "falhou":
                fato(envio.write_date, "Mensagem não entregue: %s" % rotulo, "gz-mk-falha")
        if registro.gz_rc_devolvido_em:
            fato(registro.gz_rc_devolvido_em, "Devolvido para corrigir: %s" % texto_seguro(
                registro.gz_rc_devolvido_motivo or "", 120, dados=False), "gz-mk-sis")
        fatos.sort(key=lambda f: f[0])
        tempo = [{"titulo": titulo, "quando": pedido._gz_hora_local(momento, "%d/%m · %H:%M"),
                  "marca": marca} for momento, titulo, marca in fatos[-TEMPO_MAXIMO:]]
        pendente = self._gz_fv_pendente(pedido, termos)
        if pendente:
            tempo.append({"titulo": pendente, "quando": "aguardando", "marca": "gz-mk-pendente"})
        return tempo

    @api.model
    def _gz_fv_pendente(self, pedido, termos):
        if pedido._gz_rc_aguarda_papel():
            return "Termo assinado em papel"
        if pedido.gz_rc_devolvido_em:
            return "Correção do associado"
        if termos.filtered(lambda t: t.estado != "assinado"):
            return "Assinatura do titular"
        if pedido.tipo == "cadastro" and pedido._gz_fotos_faltando():
            return "Fotos"
        return ""
