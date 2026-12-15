# -*- coding: utf-8 -*-
"""O **relatório semanal ao gestor** da Gestão de Contratos (guia §5 R4; parecer 08 §6; parecer 07
§7.9), por unidade, para os responsáveis do autoatendimento dela, por e-mail interno.

O que vai (da semana — desde o último envio, no máximo 14 dias):

* as **correções** feitas pela recepção (quem, quantas): "Corrigir" com o associado no balcão e o
  "Editar contrato" (aditivo, troca de UC, exclusão);
* os contratos **preenchidos e aprovados pela mesma pessoa** (A9: permitido, mas o gestor vê; o dado
  é gravado na aprovação, `gz_rc_mesma_pessoa`, R3);
* os **"Não fui eu"** (pedidos bloqueados);
* os **pedidos de desistência e de cancelamento** registrados (A3), quantos nos 7 dias;
* o **tempo médio de conferência** (de "Na conferência desde" à aprovação pela área);
* as **mensagens não entregues** pendentes agora (a aba "Ligar");
* V4 (conselho V3, OPS-2): as **exclusões e cancelamentos concluídos** na semana pelos termos da
  Gestão de Contratos, com o NÚMERO do termo (o link abre o termo e o papel assinado no Odoo) —
  para o gestor bater o olho, sem trava nova.

**Sem dado sensível no e-mail**: nada do associado (nome, CPF, telefone, endereço, UC) — só os
nomes das recepcionistas, os NÚMEROS dos pedidos e dos registros (com o link para o Odoo, onde o
gestor vê o resto com o acesso dele) e as contagens. A rotina não manda duas vezes na mesma semana
(`gz_rc_semanal_enviado_em`); unidade sem a Gestão de Contratos ligada fica de fora.
"""
import logging
from datetime import timedelta

import pytz

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

SEMANA_DIAS = 7
JANELA_MAXIMA_DIAS = 14
#: o envio que a rotina repete antes disto não sai de novo
INTERVALO_MINIMO_DIAS = 6
LISTA_MAXIMA = 30


def _duracao(segundos):
    if segundos is None:
        return "—"
    minutos = int(round(segundos / 60.0))
    if minutos < 60:
        return "%d min" % minutos
    horas, minutos = divmod(minutos, 60)
    if horas < 48:
        return "%d h %02d min" % (horas, minutos)
    return "%d dias e %d h" % divmod(horas, 24)


class ResCompanyRelatorioSemanal(models.Model):
    _inherit = "res.company"

    gz_rc_semanal_enviado_em = fields.Datetime(
        "Relatório semanal da Gestão de Contratos enviado em", readonly=True, copy=False,
        help="A última vez que o relatório semanal desta unidade foi enviado aos responsáveis.")


class GzRecepcaoRelatorioSemanal(models.AbstractModel):
    _name = "gz.recepcao.relatorio.semanal"
    _description = "Gestão de Contratos: relatório semanal ao gestor"

    # ── os números ──────────────────────────────────────────────────────
    @api.model
    def _gz_dados(self, unidade, inicio, fim):
        """O conteúdo do relatório (sem dado do associado). `inicio`/`fim`: UTC, sem fuso."""
        env = self.env(su=True)
        Correcao = env["gz.recepcao.correcao"]
        Adesao = env["gz.clinica.adesao"]
        periodo = [("company_id", "=", unidade.id)]
        correcoes = Correcao.search([("empresa_id", "=", unidade.id), ("data", ">=", inicio),
                                     ("data", "<=", fim), ("origem", "in", ("recepcao", "aditivo"))])
        por_pessoa = {}
        for correcao in correcoes:
            nome = correcao.usuario_nome or correcao.usuario_id.name or "—"
            linha = por_pessoa.setdefault(nome, {"nome": nome, "corrigiu": 0, "editou": 0})
            linha["corrigiu" if correcao.origem == "recepcao" else "editou"] += 1
        mesma = Adesao.search(periodo + [("gz_rc_mesma_pessoa", "=", True),
                                         ("concluida_em", ">=", inicio),
                                         ("concluida_em", "<=", fim)], order="id")
        bloqueados = Adesao.search(periodo + [("gz_rc_suspeita_em", ">=", inicio),
                                              ("gz_rc_suspeita_em", "<=", fim)], order="id")
        pedidos_cancelar = env["gz.recepcao.desistencia"].search(
            [("empresa_id", "=", unidade.id), ("create_date", ">=", inicio),
             ("create_date", "<=", fim)], order="id")
        aprovacoes = env["gz.recepcao.log"].search(
            [("empresa_id", "=", unidade.id), ("ato", "=", "aprovou"), ("data", ">=", inicio),
             ("data", "<=", fim), ("pedido_id", "!=", False)])
        tempos = [max((linha.data - linha.pedido_id.enviada_em).total_seconds(), 0)
                  for linha in aprovacoes if linha.pedido_id.enviada_em]
        nao_entregues = Adesao.search_count(
            env["gz.recepcao.consulta"]._gz_dominio_aba(unidade, "ligar"))
        # R4c: só a CONTAGEM dos lembretes de cooperativa em aberto (o aviso é manual, na área)
        lembretes = Adesao.search_count(
            env["gz.recepcao.consulta"]._gz_dom_lembrete(unidade))
        base = unidade.get_base_url().rstrip("/")
        ligacoes, declinios = self._gz_ligacoes(env, unidade, inicio, fim)
        coop = env["gz.recepcao.consulta"]._gz_coop_resumo(unidade)
        saidas = self._gz_saidas(env, unidade, inicio, fim)

        def pedido(rec, extra=""):
            return {"numero": rec.name or "", "url": "%s/odoo/gz.clinica.adesao/%d" % (base, rec.id),
                    "extra": extra}

        return {
            "unidade": unidade._gz_adesao_nome_unidade(),
            "de": self._gz_dia(unidade, inicio), "ate": self._gz_dia(unidade, fim),
            "correcoes": sorted(por_pessoa.values(), key=lambda l: l["nome"].lower()),
            "correcoes_total": len(correcoes),
            "mesma_pessoa": [pedido(rec, rec.gz_rc_preenchido_por_id.name or "")
                             for rec in mesma[:LISTA_MAXIMA]],
            "mesma_pessoa_total": len(mesma),
            "nao_fui_eu": [pedido(rec, rec.gz_rc_suspeita_por_id.name or "")
                           for rec in bloqueados[:LISTA_MAXIMA]],
            "nao_fui_eu_total": len(bloqueados),
            "cancelamentos": [{"numero": rec.name, "extra": "nos 7 dias" if rec.dentro_7_dias
                               else "", "url": "%s/odoo/gz.recepcao.desistencia/%d" % (base, rec.id)}
                              for rec in pedidos_cancelar[:LISTA_MAXIMA]],
            "cancelamentos_total": len(pedidos_cancelar),
            "desistencias_total": len(pedidos_cancelar.filtered("dentro_7_dias")),
            "lembretes_cooperativa": lembretes,
            "saidas": [dict(x, url="%s/odoo/gz.contrato/%d" % (base, x["id"]))
                       for x in saidas[:LISTA_MAXIMA]],
            "saidas_total": len(saidas),
            "tempo_medio": _duracao(sum(tempos) / len(tempos) if tempos else None),
            "aprovacoes_total": len(aprovacoes),
            "nao_entregues": nao_entregues,
            # FR8: as ligações por resultado, os declínios por motivo e a receita parada
            "ligacoes": ligacoes, "ligacoes_total": sum(x["n"] for x in ligacoes),
            "declinios": declinios,
            # FR11: sem a marca "Autorizado", o que interessa é o que falta ENVIAR
            "coop_a_enviar": coop["a_enviar"],
            "link_acessos": "%s/odoo/gestao-contratos-acessos" % base,
            "link_cancelamentos": "%s/odoo/gestao-contratos-cancelamentos" % base,
        }

    @api.model
    def _gz_saidas(self, env, unidade, inicio, fim):
        """V4 (OPS-2): os termos de exclusão e cancelamento da área (FR14 e "Editar contrato")
        assinados na semana com a saída concluída: [{"id", "numero", "extra"}] (sem dado do
        associado: o número do termo, o tipo e se foi em papel)."""
        termos = env["gz.contrato"].search([
            ("company_id", "=", unidade.id), ("estado", "=", "assinado"),
            ("data_assinatura", ">=", inicio), ("data_assinatura", "<=", fim),
            ("efeito_estado", "!=", "falhou"),
            "|", ("gz_rc_saida", "!=", False), ("gz_rc_exclusao_motivo", "!=", False)],
            order="data_assinatura asc, id asc")
        itens = []
        for termo in termos:
            tipo = "Cancelamento" if termo.gz_rc_saida == "cancelamento" else "Exclusão"
            detalhes = [tipo, "papel" if termo.assinatura_meio == "papel" else "celular"]
            if termo.gz_rc_saida_multa_estado == "a_conferir":
                detalhes.append("multa a conferir")
            itens.append({"id": termo.id, "numero": termo.name or "",
                          "extra": " · ".join(detalhes)})
        return itens

    @api.model
    def _gz_ligacoes(self, env, unidade, inicio, fim):
        """([{"rotulo", "n"}] por resultado, [{"rotulo", "n"}] dos declínios por motivo) — do
        registro da área (ato "ligou": "contexto:resultado[:motivo]"; o antigo, só "resultado")."""
        from .consultas import RESULTADOS_LIGACAO, RESULTADOS_RETENCAO
        rotulos = dict(RESULTADOS_RETENCAO)
        rotulos.update(RESULTADOS_LIGACAO)
        rotulos.update({"atendeu": "Atendeu", "manteve": "Retenção: manteve o contrato",
                        "mantem_cancelamento": "Retenção: mantém o cancelamento"})
        por_resultado, por_motivo = {}, {}
        linhas = env["gz.recepcao.log"].search(
            [("empresa_id", "=", unidade.id), ("ato", "=", "ligou"), ("data", ">=", inicio),
             ("data", "<=", fim)])
        for linha in linhas:
            partes = (linha.campo or "").split(":", 2)
            resultado = partes[1] if len(partes) > 1 else partes[0]
            if resultado in ("nao_atendeu", "numero_errado", "caixa_postal"):
                # "Número errado" e "Caixa postal" contam como "não atendeu"
                chave = "Retenção: não atendeu" if partes[0] == "retencao" else "Não atendeu"
            else:
                chave = rotulos.get(resultado, "Outro")
            por_resultado[chave] = por_resultado.get(chave, 0) + 1
            if resultado == "declinou":
                motivo = partes[2] if len(partes) > 2 and partes[2] else "Sem motivo"
                por_motivo[motivo] = por_motivo.get(motivo, 0) + 1

        def lista(contagem):
            return [{"rotulo": rotulo, "n": n}
                    for rotulo, n in sorted(contagem.items(), key=lambda x: (-x[1], x[0]))]
        return lista(por_resultado), lista(por_motivo)

    @api.model
    def _gz_dia(self, unidade, momento):
        fuso = pytz.timezone(unidade.partner_id.tz or "America/Sao_Paulo")
        return pytz.utc.localize(momento).astimezone(fuso).strftime("%d/%m/%Y")

    # ── o envio ─────────────────────────────────────────────────────────
    @api.model
    def _gz_enviar(self, unidade, agora=None, forcar=False):
        """Monta e põe na fila de e-mail o relatório da unidade. Devolve o `mail.mail` (ou vazio:
        já enviado nesta semana, ou sem destinatário com e-mail)."""
        agora = agora or fields.Datetime.now()
        empresa = unidade.sudo()
        ultimo = empresa.gz_rc_semanal_enviado_em
        if not forcar and ultimo and ultimo > agora - timedelta(days=INTERVALO_MINIMO_DIAS):
            return self.env["mail.mail"]
        inicio = max(ultimo or agora - timedelta(days=SEMANA_DIAS),
                     agora - timedelta(days=JANELA_MAXIMA_DIAS))
        destinatarios = empresa._gz_adesao_responsaveis().filtered(
            lambda u: u.active and u.partner_id.email)
        if not destinatarios:
            _logger.warning("Gestão de Contratos: relatório semanal de %s sem destinatário com "
                            "e-mail (responsáveis do autoatendimento).", empresa.name)
            return self.env["mail.mail"]
        dados = self._gz_dados(empresa, inicio, agora)
        corpo = self.env["ir.qweb"].sudo()._render(
            "gz_portal_recepcao.email_relatorio_semanal", {"d": dados})
        assunto = "Gestão de Contratos — %s — semana de %s a %s" % (
            dados["unidade"], dados["de"], dados["ate"])
        email = self.env["mail.mail"].sudo().create({
            "subject": assunto, "body_html": corpo,
            "email_from": empresa.email_formatted or self.env.ref(
                "base.partner_root").email_formatted or False,
            "recipient_ids": [(6, 0, destinatarios.partner_id.ids)],
            "auto_delete": True,
        })
        empresa.write({"gz_rc_semanal_enviado_em": agora})
        return email

    @api.model
    def _cron_enviar(self):
        """A rotina semanal: uma unidade por vez (a falha de uma não segura as outras)."""
        enviados = 0
        for unidade in self.env["res.company"].sudo().search([("gz_rc_ligada", "=", True)]):
            try:
                with self.env.cr.savepoint():
                    enviados += len(self._gz_enviar(unidade))
            except Exception:  # noqa: BLE001 — uma unidade não derruba as outras
                _logger.exception("Gestão de Contratos: relatório semanal de %s falhou.",
                                  unidade.name)
        return enviados
