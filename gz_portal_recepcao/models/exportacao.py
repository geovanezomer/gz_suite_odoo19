# -*- coding: utf-8 -*-
"""Obra 0811, item 2 (PROBLEMAS_v2; ENG-REL §3.1, SEG-6, PRD §5-I e padrões 10/11): BAIXAR o
relatório não é ENVIAR à cooperativa.

* O download (PDF ou pacote, nos três relatórios) registra AQUI o que saiu: unidade, convênio,
  tipo, período, os eventos e os termos das linhas, quem e quando (`_gz_registrar`). Nada vira
  "enviado" por baixar.
* A tela pergunta "Já enviou?" (V4, dono 09/11 19:04 — conselho V3: no lugar do "Você já enviou
  este relatório…?", do "Não vou enviar" e do "Já avisei") — uma faixa no fluxo da página, que o servidor mostra enquanto houver download sem
  resposta (até 7 dias, desta unidade e deste usuário): funciona sem JS. "Sim" (`_gz_responder`)
  marca EXATAMENTE o que estava no arquivo: o ciclo de cada evento (`gz.recepcao.cooperativa`, pelo
  ponto único `_gz_marcar_enviado`, com quem e quando) e o lembrete "avise a cooperativa" do termo
  da FR14 de cada linha de saída (Q-REL-8) e, no relatório de inclusão, a pergunta de segunda-feira
  da semana certa (`fr13.py`; V15, dono 10/11 13:03: a pergunta de segunda voltou). "Ainda não" só esconde a pergunta desta vez. O mesmo
  arquivo baixado por duas pessoas: o primeiro "Sim" vale para as duas (a faixa some quando nada
  do arquivo falta confirmar). As respostas "Não vou enviar" dos registros antigos ficam só para
  leitura.
* "Desfazer" (PRD padrão 10, aceito na CD-12): quem respondeu "Sim" desfaz até o fim do dia (o dia
  da unidade) — volta só o que AQUELE "Sim" marcou, e o registro guarda as duas coisas.
* Só o servidor grava (a área, em `sudo`, pela porta); não se apaga; o que foi baixado não muda; a
  resposta "Sim" só muda pelo "Desfazer". Gestor e administrador leem; a recepção, só pela área.
"""
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca
from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro

from .relatorio import TIPO_TEXTOS, TIPOS_RELATORIO, contagem, periodo_curto

#: até quantos dias o download sem resposta continua perguntando (e pode ser respondido)
PENDENTE_DIAS = 7
#: quantas perguntas (downloads diferentes) a tela mostra de uma vez
PENDENTES_TELA = 3
#: V4: a tela só responde "sim" ("Já enviou?"); "nao" fica para LER os registros antigos
RESPOSTAS = [("nao", "Não vai enviar"), ("sim", "Enviou ao convênio")]
FORMATOS = [("pdf", "Relatório em PDF"), ("pacote", "Pacote (relatório + contratos)")]
#: o que muda depois de criada (a resposta); o resto é o que foi baixado e não muda
CAMPOS_RESPOSTA = frozenset(("resposta", "respondido_por_id", "respondido_em",
                             "termo_avisado_ids", "semana", "semana_antes", "ciclos_antes"))
#: a marca do servidor que deixa o "Desfazer" mexer num "Sim" (`gz_clinica/models/gz_marcas.py`)
MARCA_DESFAZER = "gz_rc_desfazer_envio"
TEXTO_SO_A_AREA = "O relatório baixado e a resposta são gravados só pela Gestão de Contratos."
TEXTO_NAO_DESFAZ = ("Este envio não pode mais ser desfeito: só no mesmo dia, por quem respondeu "
                    "\"Sim\" ao \"Já enviou?\".")


class GzRecepcaoExportacao(models.Model):
    _name = "gz.recepcao.exportacao"
    _description = "Gestão de Contratos: relatório baixado e a resposta (enviou ao convênio?)"
    _order = "id desc"
    _rec_name = "tipo"

    empresa_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True,
                                 index=True)
    convenio_id = fields.Many2one("res.partner", "Convênio", readonly=True)
    tipo = fields.Selection(TIPOS_RELATORIO, "Relatório", required=True, readonly=True)
    formato = fields.Selection(FORMATOS, "O que baixou", required=True, readonly=True)
    inicio = fields.Date("De", required=True, readonly=True)
    fim = fields.Date("Até", required=True, readonly=True)
    chave = fields.Char(
        "Página", readonly=True, index=True,
        help="O código da página de onde o arquivo foi baixado: une o PDF e o pacote baixados da "
             "mesma tela (uma resposta vale para os dois).")
    evento_ids = fields.Many2many("gz.clinica.vinculo.evento", "gz_rc_exportacao_evento_rel",
                                  "exportacao_id", "evento_id", "Eventos no arquivo",
                                  readonly=True)
    termo_ids = fields.Many2many(
        "gz.contrato", "gz_rc_exportacao_termo_rel", "exportacao_id", "termo_id",
        "Termos de saída no arquivo", readonly=True,
        help="Os termos da FR14 (e do sistema antigo) das linhas de exclusão e cancelamento: o "
             "\"Sim\" do \"Já enviou?\" marca o lembrete \"avise a cooperativa\" de cada um.")
    linhas = fields.Integer("Linhas", readonly=True)
    usuario_id = fields.Many2one("res.users", "Baixado por", required=True, readonly=True,
                                 index=True, ondelete="restrict")
    resposta = fields.Selection(RESPOSTAS, "Resposta", readonly=True, index=True)
    respondido_por_id = fields.Many2one("res.users", "Respondido por", readonly=True,
                                        ondelete="restrict")
    respondido_em = fields.Datetime("Respondido em", readonly=True)
    # o que ESTE "Sim" marcou fora dos ciclos (para o "Desfazer" voltar exatamente isso)
    termo_avisado_ids = fields.Many2many(
        "gz.contrato", "gz_rc_exportacao_avisado_rel", "exportacao_id", "termo_id",
        "Lembretes marcados por este \"Sim\"", readonly=True)
    semana = fields.Char("Semana respondida (ISO)", readonly=True,
                         help="A pergunta de segunda-feira que este \"Sim\" respondeu.")
    semana_antes = fields.Char("Resposta da semana antes do \"Sim\"", readonly=True)
    ciclos_antes = fields.Json(
        "Ciclos antes do \"Sim\"", readonly=True, copy=False,
        help="{id do ciclo: [enviado em, id de quem]} dos ciclos que este \"Sim\" marcou, como "
             "estavam antes (o \"Desfazer\" devolve, quando nenhum outro \"Sim\" vale para eles).")

    # ── só o servidor grava; o que foi baixado não muda; nada se apaga ──
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(TEXTO_SO_A_AREA)
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(TEXTO_SO_A_AREA)
        if set(vals) - CAMPOS_RESPOSTA:
            raise UserError("O relatório baixado não muda: só a resposta.")
        if not gz_marca(self.env, MARCA_DESFAZER) and self.filtered(
                lambda exportacao: exportacao.resposta == "sim"):
            raise UserError("O \"Sim\" do \"Já enviou?\" não muda (só o \"Desfazer\" de quem "
                            "respondeu, no mesmo dia).")
        return super().write(vals)

    def unlink(self):
        raise UserError("O registro do relatório baixado não se apaga.")

    # ── apoio ──────────────────────────────────────────────────────────
    @api.model
    def _gz_local(self, unidade, momento):
        return pytz.utc.localize(momento).astimezone(unidade._gz_fuso())

    @api.model
    def _gz_dominio_pendente(self, ator, dias=PENDENTE_DIAS):
        return [("empresa_id", "=", ator.unidade.id), ("usuario_id", "=", self.env.uid),
                ("resposta", "=", False),
                ("create_date", ">=", fields.Datetime.now() - timedelta(days=dias))]

    @api.model
    def _gz_descricao(self, exportacao):
        """ "Relatório de exclusão · 02/11 a 08/11 · 3 exclusões" (sem dado pessoal)."""
        tipo = exportacao.tipo or "inclusao"
        return "%s · %s · %s" % (TIPO_TEXTOS[tipo]["titulo"],
                                 periodo_curto(exportacao.inicio, exportacao.fim),
                                 contagem(tipo, exportacao.linhas))

    @api.model
    def _gz_cooperativa(self, exportacao):
        nome = self.env["gz.recepcao.consulta"]._gz_convenio_nome(exportacao.convenio_id)
        return nome or "cooperativa"

    # ── 1. o download ──────────────────────────────────────────────────
    @api.model
    def _gz_registrar(self, ator, dados, formato, chave):
        """Registra o arquivo que saiu (a rota já montou o PDF ou o ZIP): as linhas de `dados`
        (as da tela, `_gz_relatorio_dados`) com os eventos e os termos de saída delas."""
        linhas = dados.get("linhas") or []
        eventos = [evento for linha in linhas for evento in linha.get("eventos") or []]
        termos = [linha["avisar_termo_id"] for linha in linhas if linha.get("avisar_termo_id")]
        return self.sudo().create({
            "empresa_id": ator.unidade.id, "convenio_id": dados["convenio"].id,
            "tipo": dados["relatorio"], "formato": formato,
            "inicio": dados["inicio"], "fim": dados["fim"], "chave": chave or False,
            "evento_ids": [(6, 0, list(dict.fromkeys(eventos)))],
            "termo_ids": [(6, 0, list(dict.fromkeys(termos)))],
            "linhas": len(linhas), "usuario_id": self.env.uid})

    # ── 2. a pergunta ──────────────────────────────────────────────────
    @api.model
    def _gz_achar(self, ator, chave=None, exportacao_id=None):
        """Os downloads SEM resposta desta unidade e deste usuário (até 7 dias) que a resposta
        alcança: pelo número (a faixa; vale para os da mesma página) ou pela página (`chave`, a
        pergunta que aparece com JS logo depois do download). Outra unidade, outro usuário, número
        forjado ou o arquivo que ainda não terminou de sair: vazio."""
        dominio = self._gz_dominio_pendente(ator)
        Exportacao = self.sudo()
        if exportacao_id:
            alvo = Exportacao.search(dominio + [("id", "=", exportacao_id)], limit=1)
            if not alvo:
                return alvo
            # dono (10/11): baixar o MESMO relatório (tipo, convênio e período) duas vezes é um envio
            # só — o "Sim" responde todos os downloads iguais, de qualquer página
            return Exportacao.search(dominio + self._gz_dominio_mesmo(alvo)) | (
                Exportacao.search(dominio + [("chave", "=", alvo.chave)]) if alvo.chave else alvo)
        if chave:
            return Exportacao.search(dominio + [("chave", "=", chave)])
        return Exportacao.browse()

    @api.model
    def _gz_dominio_mesmo(self, exportacao):
        """O mesmo relatório: tipo, convênio e período iguais (a página de onde saiu não importa)."""
        return [("tipo", "=", exportacao.tipo), ("convenio_id", "=", exportacao.convenio_id.id),
                ("inicio", "=", exportacao.inicio), ("fim", "=", exportacao.fim)]

    @api.model
    def _gz_falta_confirmar(self, exportacoes):
        """Ainda há o que confirmar nestes arquivos? (Outra pessoa pode ter respondido "Sim" ao
        mesmo período: o primeiro "Sim" vale para as duas.)"""
        eventos = exportacoes.evento_ids
        if eventos and self.env["gz.recepcao.cooperativa"].sudo().search_count(
                [("evento_id", "in", eventos.ids), ("exportacao_id", "!=", False)]) < len(eventos):
            return True
        return bool(exportacoes.termo_ids.sudo().filtered(
            lambda termo: not termo.gz_rc_saida_coop_em))

    @api.model
    def _gz_pendentes(self, ator, ocultar=None):
        """As perguntas da faixa: [{"id", "pergunta", "detalhe"}] — UMA por relatório (tipo, convênio e
        período; PDF, pacote e downloads repetidos juntos), a mais recente primeiro, até 3. `ocultar`: o número que a
        pessoa respondeu "Ainda não" agora (some só desta vez; volta na próxima visita)."""
        exportacoes = self.sudo().search(self._gz_dominio_pendente(ator), order="id desc",
                                         limit=30)
        grupos, ordem = {}, []
        for exportacao in exportacoes:
            # dono (10/11): o mesmo relatório (tipo, convênio e período) baixado 2× = UMA pergunta
            chave = (exportacao.tipo, exportacao.convenio_id.id, exportacao.inicio, exportacao.fim)
            if chave not in grupos:
                grupos[chave] = self.sudo().browse()
                ordem.append(chave)
            grupos[chave] |= exportacao
        itens = []
        for chave in ordem:
            grupo = grupos[chave]
            if ocultar and ocultar in grupo.ids:
                continue
            if not self._gz_falta_confirmar(grupo):
                continue
            itens.append(self._gz_resumo(ator, grupo))
            if len(itens) == PENDENTES_TELA:
                break
        return itens

    @api.model
    def _gz_resumo(self, ator, grupo):
        principal = grupo.sorted("id")[:1]
        baixado = self._gz_local(ator.unidade, max(grupo.mapped("create_date")))
        return {
            "id": principal.id, "relatorio": principal.tipo,
            # V4 (dono, 09/11 19:04): UMA pergunta só — "Já enviou?"
            "pergunta": "Já enviou?",
            "detalhe": "%s à %s · baixado em %s às %s. Baixar não conta como envio." % (
                self._gz_descricao(principal), self._gz_cooperativa(principal),
                baixado.strftime("%d/%m"), baixado.strftime("%H:%M")),
        }

    # ── 3. a resposta ──────────────────────────────────────────────────
    @api.model
    def _gz_responder(self, ator, exportacoes, resposta):
        """{"ok", "repetido", "erro", "marcados", "termos"} — "sim" ("Já enviou?") marca
        EXATAMENTE o que estava no arquivo. Com a trava da unidade (a mesma da marca do ciclo);
        repetida (o Odoo repete a requisição num conflito) não faz nada de novo. V4: só "sim" (o
        "Não vou enviar" saiu)."""
        unidade = ator.unidade
        if resposta != "sim":
            return {"ok": False, "repetido": False, "erro": "Escolha uma resposta.",
                    "marcados": 0, "termos": 0}
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (8551, unidade.id))
        exportacoes.invalidate_recordset(["resposta"])
        exportacoes = exportacoes.sudo().filtered(
            lambda exportacao: not exportacao.resposta and exportacao.empresa_id == unidade)
        if not exportacoes:
            return {"ok": True, "repetido": True, "erro": "", "marcados": 0, "termos": 0}
        agora = fields.Datetime.now()
        valores = {"resposta": resposta, "respondido_por_id": self.env.uid,
                   "respondido_em": agora}
        principal = exportacoes.sorted("id")[:1]
        Ciclo = self.env["gz.recepcao.cooperativa"].sudo()
        # como os ciclos ainda sem "Sim" estavam (o "Desfazer" devolve se nenhum outro "Sim" valer)
        antes_ciclos = {str(ciclo.id): [fields.Datetime.to_string(ciclo.enviado_em) or False,
                                        ciclo.enviado_por_id.id or False]
                        for ciclo in Ciclo.search([("evento_id", "in", exportacoes.evento_ids.ids),
                                                   ("exportacao_id", "=", False)])}
        marcados = self.env["gz.recepcao.relatorio"]._gz_marcar_enviado(
            unidade, exportacoes.evento_ids, exportacao=principal)
        marcou = Ciclo.search([("exportacao_id", "=", principal.id)])
        termos = self._gz_avisar_termos(ator, exportacoes, agora)
        semana, antes = self._gz_responder_semana(unidade, exportacoes)
        principal.write(dict(valores, termo_avisado_ids=[(6, 0, termos.ids)],
                             semana=semana or False, semana_antes=antes or False,
                             ciclos_antes={chave: par for chave, par in antes_ciclos.items()
                                           if int(chave) in marcou.ids}))
        (exportacoes - principal).write(valores)
        self.env["gz.recepcao.log"]._gz_registrar(
            "confirmou_envio", empresa=unidade,
            campo="%s · por declaração" % self._gz_descricao(principal))
        return {"ok": True, "repetido": False, "erro": "", "marcados": marcados,
                "termos": len(termos)}

    @api.model
    def _gz_avisar_termos(self, ator, exportacoes, agora):
        """Q-REL-8: o "Sim" de um relatório de saída marca o lembrete "avise a cooperativa" do termo
        da FR14 (ou do sistema antigo) de cada linha — 1 termo = 1 linha —, o que ainda não estava
        marcado, com a nota no termo (como o "Já avisei")."""
        unidade = ator.unidade
        termos = exportacoes.termo_ids.sudo().filtered(
            lambda termo: termo.company_id == unidade and termo.gz_rc_saida
            and termo.estado == "assinado" and not termo.gz_rc_saida_coop_em)
        if not termos:
            return termos
        termos.write({"gz_rc_saida_coop_em": agora, "gz_rc_saida_coop_por_id": self.env.uid})
        Saida = self.env["gz.recepcao.saida"]
        quem = self.env.user.sudo().name or ""
        quando = Saida._gz_local(unidade, agora)
        for termo in termos:
            Saida._gz_nota(termo, "Cooperativa avisada pela recepção: %s (no relatório marcado "
                                  "como enviado). Por %s em %s." % (termo._gz_rc_saida_lembrete(),
                                                                    quem, quando))
        return termos

    @api.model
    def _gz_responder_semana(self, unidade, exportacoes):
        """(semana, resposta de antes) — no relatório de INCLUSÃO, o "Sim" responde a pergunta de
        segunda-feira da semana certa (2610n, `_gz_responder_exportou`; V15, dono 10/11 13:03: a
        pergunta de segunda voltou). Nada respondido: (False, False)."""
        if "inclusao" not in exportacoes.mapped("tipo"):
            return False, False
        Semana = self.env["gz.recepcao.envio.semana"]
        semana = Semana._gz_semana_do_exportou(unidade)
        if not semana:
            return False, False
        antes = Semana.sudo().search([("empresa_id", "=", unidade.id), ("semana", "=", semana)],
                                     limit=1).resposta or ""
        if not Semana._gz_responder_exportou(unidade):
            return False, False
        return semana, antes

    # ── 4. desfazer (até o fim do dia, quem respondeu) ─────────────────
    @api.model
    def _gz_hoje_utc(self, unidade):
        fuso = unidade._gz_fuso()
        return fuso.localize(datetime.combine(unidade._gz_hoje(), time.min)).astimezone(
            pytz.utc).replace(tzinfo=None)

    @api.model
    def _gz_confirmadas_hoje(self, ator):
        """Os "Sim" de hoje deste usuário nesta unidade (o que ainda dá para desfazer):
        [{"id", "texto", "lembretes"}] — PRD §5-I2."""
        exportacoes = self.sudo().search([
            ("empresa_id", "=", ator.unidade.id), ("respondido_por_id", "=", self.env.uid),
            ("resposta", "=", "sim"), ("respondido_em", ">=", self._gz_hoje_utc(ator.unidade))],
            order="respondido_em desc, id asc", limit=20)
        itens, vistos = [], set()
        primeiro = primeiro_nome_seguro(self.env.user.sudo().name or "")
        for exportacao in exportacoes:
            # um "Sim" = o grupo que ele respondeu (a mesma página, e os downloads do mesmo
            # relatório no mesmo ato — `_gz_grupo_do_sim`, o mesmo do "Desfazer")
            if exportacao.id in vistos:
                continue
            grupo = self._gz_grupo_do_sim(exportacao)
            vistos.update(grupo.ids)
            principal = grupo.sorted("id")[:1]
            quando = self._gz_local(ator.unidade, principal.respondido_em)
            n = len(grupo.termo_avisado_ids)
            itens.append({
                "id": principal.id,
                "texto": "Registrado: enviado à %s em %s, por %s." % (
                    self._gz_cooperativa(principal), quando.strftime("%d/%m"), primeiro or "você"),
                "detalhe": self._gz_descricao(principal),
                "lembretes": "" if not n else (
                    "O lembrete \"avise a cooperativa\" desta saída foi marcado." if n == 1 else
                    "Os lembretes \"avise a cooperativa\" destas %d saídas foram marcados." % n),
            })
            if len(itens) == PENDENTES_TELA:
                break
        return itens

    @api.model
    def _gz_desfazer_ciclos(self, unidade, grupo):
        """Os ciclos que este "Sim" marcou: ficam com o "Sim" mais recente de OUTRO arquivo que ainda
        vale para o evento (outra pessoa confirmou o mesmo envio); sem nenhum, voltam ao que eram
        antes deste "Sim" (o "Enviado em" antigo, do download de antes da obra, não se perde)."""
        Ciclo = self.env["gz.recepcao.cooperativa"].sudo()
        ciclos = Ciclo.search([("exportacao_id", "in", grupo.ids)])
        if not ciclos:
            return
        outros = self.sudo().search([
            ("empresa_id", "=", unidade.id), ("resposta", "=", "sim"), ("id", "not in", grupo.ids),
            ("evento_ids", "in", ciclos.evento_id.ids)], order="respondido_em desc, id desc")
        antes = {}
        for exportacao in grupo:
            antes.update(exportacao.ciclos_antes or {})
        for ciclo in ciclos:
            valido = outros.filtered(lambda e, ev=ciclo.evento_id: ev in e.evento_ids)[:1]
            if valido:
                ciclo.write({"enviado_em": valido.respondido_em,
                             "enviado_por_id": valido.respondido_por_id.id,
                             "exportacao_id": valido.id})
                continue
            em, por = antes.get(str(ciclo.id)) or (False, False)
            ciclo.write({"enviado_em": fields.Datetime.to_datetime(em) if em else False,
                         "enviado_por_id": por or False, "exportacao_id": False})

    @api.model
    def _gz_grupo_do_sim(self, alvo):
        """O que AQUELE "Sim" respondeu — o mesmo grupo que o "Sim" alcança (`_gz_achar`): os
        arquivos da mesma página (a `chave`) e, desde o ajuste do dono de 10/11, os downloads do
        MESMO relatório (tipo, convênio e período, `_gz_dominio_mesmo`) respondidos no mesmo ato
        (o mesmo `respondido_em`, gravado de uma vez). Um "Sim" anterior do mesmo relatório não
        entra (é outro envio)."""
        base = [("empresa_id", "=", alvo.empresa_id.id),
                ("respondido_por_id", "=", alvo.respondido_por_id.id), ("resposta", "=", "sim")]
        grupo = alvo | self.sudo().search(base + [("respondido_em", "=", alvo.respondido_em)]
                                          + self._gz_dominio_mesmo(alvo))
        if alvo.chave:
            grupo |= self.sudo().search(base + [("chave", "=", alvo.chave)])
        return grupo

    @api.model
    def _gz_desfazer(self, ator, exportacao_id):
        """{"ok", "erro"} — volta o que AQUELE "Sim" marcou: os ciclos (o "a enviar" volta) e os
        lembretes dos termos (os que ninguém mexeu depois) e a pergunta de segunda (se ela ainda
        está com o "Sim" desta pessoa). A pergunta volta a aparecer; o registro guarda os dois."""
        unidade = ator.unidade
        alvo = self.sudo().search([
            ("id", "=", exportacao_id or 0), ("empresa_id", "=", unidade.id),
            ("respondido_por_id", "=", self.env.uid), ("resposta", "=", "sim"),
            ("respondido_em", ">=", self._gz_hoje_utc(unidade))], limit=1)
        if not alvo:
            return {"ok": False, "erro": TEXTO_NAO_DESFAZ}
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (8551, unidade.id))
        grupo = self._gz_grupo_do_sim(alvo)
        self._gz_desfazer_ciclos(unidade, grupo)
        termos = grupo.termo_avisado_ids.sudo().filtered(
            lambda termo: termo.gz_rc_saida_coop_em == alvo.respondido_em
            and termo.gz_rc_saida_coop_por_id.id == self.env.uid)
        if termos:
            termos.write({"gz_rc_saida_coop_em": False, "gz_rc_saida_coop_por_id": False})
            Saida = self.env["gz.recepcao.saida"]
            for termo in termos:
                Saida._gz_nota(termo, "Desfeito pela recepção: a cooperativa ainda não foi "
                                      "avisada (%s)." % termo._gz_rc_saida_lembrete())
        # V15: a pergunta de segunda que este "Sim" respondeu volta ao que era (se ninguém mexeu)
        com_semana = grupo.filtered("semana")
        linhas = self.env["gz.recepcao.envio.semana"].sudo().search(
            [("empresa_id", "=", unidade.id), ("semana", "in", com_semana.mapped("semana"))])
        for exportacao in com_semana:
            linha = linhas.filtered(lambda semana, e=exportacao: semana.semana == e.semana)[:1]
            if linha.resposta == "sim" and linha.respondido_por_id.id == self.env.uid:
                linha.write({"resposta": exportacao.semana_antes or False})
        descricao = self._gz_descricao(grupo.sorted("id")[:1])
        grupo.with_context(**{MARCA_DESFAZER: MARCA}).write({
            "resposta": False, "respondido_por_id": False, "respondido_em": False,
            "termo_avisado_ids": [(5, 0, 0)], "semana": False, "semana_antes": False,
            "ciclos_antes": False})
        self.env["gz.recepcao.log"]._gz_registrar("desfez_envio", empresa=unidade,
                                                  campo=descricao)
        return {"ok": True, "erro": ""}
