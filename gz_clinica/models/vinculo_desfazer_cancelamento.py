# -*- coding: utf-8 -*-
""""Desfazer cancelamento" — obra 2011 (ciclo do contrato), onda 5, tarefa O5A (D6, C15).

**O furo (C15 / ODO-7).** O titular cancelado POR ENGANO só voltava por readesão (D6, onda 1: o
titular cancelado não se religa pela lista; "Contrato novo" é linha nova — prazos, taxa e
permanência recomeçam). Quem foi cancelado por engano ficava pagando de novo a adesão e perdia o
prazo de uso já cumprido; os dependentes viravam "inclusões" (taxa, trocas).

**Agora (D6 do dono: "cancelamento por engano, só pelo 'Desfazer cancelamento' do administrador —
mesma adesão, multa estornada").** Só o ADMINISTRADOR (`base.group_system`; o gestor não), com
motivo, e a janela "o que vai acontecer" calculada aqui (`gz_previa_desfazer_cancelamento`):

1. o titular e os dependentes que a CASCATA daquele cancelamento desligou voltam (não quem saiu
   antes por outro motivo; não quem faleceu), sem inclusão, sem troca, sem taxa, sem prazo
   recomeçando: a MESMA linha, as mesmas datas — o caminho de gravação de sistema
   (`gz_transferencia=MARCA`), que pula também a trava D6 do `write`;
2. a multa do cancelamento é estornada: fatura em rascunho → cancelada; postada → nota de crédito
   pelo assistente nativo `account.move.reversal` (o caminho que a suíte já usa:
   `gz_emissao_notas_focus._gz_estornar_via_wizard`, `gz_financeiro_br._gz_estornar_pelo_wizard`);
   o evento da multa fica anulado (`evento_anulado_id`/`anulacao_ids`, o padrão de
   `vinculo_excecoes.py`);
3. nada se apaga: o evento de cancelamento e as exclusões da cascata ficam ANULADOS (eventos novos
   "cancelamento desfeito", "multa estornada", "saída desfeita"), com o motivo — e a quarentena e as
   trocas já ignoram a exclusão anulada;
4. as consultas que o cancelamento pôs como "particular" e continuam marcadas voltam ao convênio (a
   regra única `_gz_religar_consultas_particulares`, que roda no `write` de quem volta);
5. só dentro de `DIAS_DESFAZER_CANCELAMENTO` dias do cancelamento, só se a UC não tem outro titular
   (regra da onda 1) e nenhum dos que voltariam entrou noutra família/contrato — senão a recusa
   aponta o caminho certo, "Contrato novo".

O que a cascata fez (quem perdeu o convênio, o que foi encerrado) é guardado no vínculo do titular
no momento do cancelamento (`gz_cancelamento_cascata`, só o servidor grava): é por ele que se sabe
quem saiu "pela cascata daquele cancelamento" e o que NÃO volta sozinho (pedidos, inclusões
aguardando, termos encerrados).
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_base.hoje import agora as agora_da_unidade, hoje as hoje_da_unidade

from .gz_marcas import MARCA, gz_marca
from .vinculo_cancelamento_familia import _moeda

#: D6/C15: o cancelamento por engano se desfaz até estes dias depois dele (depois: "Contrato novo")
DIAS_DESFAZER_CANCELAMENTO = 30
#: a marca do servidor que grava o registro da cascata no vínculo do titular
MARCA_CASCATA = "gz_cancelamento_cascata"
#: a frase do caminho certo quando não dá para desfazer
FRASE_CONTRATO_NOVO = ("Para voltar, faça um 'Contrato novo' (é contrato novo: prazos e "
                       "permanência recomeçam).")


class VinculoEventoDesfazerCancelamento(models.Model):
    _inherit = "gz.clinica.vinculo.evento"

    tipo = fields.Selection(
        selection_add=[("cancelamento_desfeito", "Cancelamento desfeito (engano)"),
                       ("multa_estornada", "Multa estornada (cancelamento desfeito)")],
        ondelete={"cancelamento_desfeito": "cascade", "multa_estornada": "cascade"})


class PacienteConvenioDesfazerCancelamento(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_cancelamento_cascata = fields.Json(
        "Registro da cascata do cancelamento", readonly=True, copy=False,
        help="O que o último cancelamento deste contrato fez: quem perdeu o convênio junto com o "
             "titular e o que foi encerrado. Base do \"Desfazer cancelamento\" (administrador).")

    def write(self, vals):
        if "gz_cancelamento_cascata" in vals and not (
                self.env.su and gz_marca(self.env, MARCA_CASCATA)):
            raise UserError(_("O registro do cancelamento é só do sistema."))
        return super().write(vals)

    # ── no cancelamento: guardar o que a cascata fez ─────────────────
    @api.private
    def _gz_fechar_familia_cancelada(self, perdem):
        resultado = super()._gz_fechar_familia_cancelada(perdem) or {}
        dependentes = (perdem - self).filtered(lambda v: v.tipo_titularidade == "dependente")
        self.sudo().with_context(**{MARCA_CASCATA: MARCA}).write({"gz_cancelamento_cascata": {
            "dependentes": dependentes.ids,
            "encerrados": [str(f) for f in resultado.get("encerrados") or []],
        }})
        return resultado

    # ── leituras ─────────────────────────────────────────────────────
    @api.private
    def _gz_cancelamento_vigente(self):
        """O evento de cancelamento (não anulado) que encerrou este contrato, ou vazio."""
        self.ensure_one()
        return self.env["gz.clinica.vinculo.evento"].sudo().search([
            ("vinculo_id", "=", self.id), ("tipo", "=", "cancelamento"),
            ("anulacao_ids", "=", False)], order="data desc, id desc", limit=1)

    @api.private
    def _gz_desfazer_dados(self):
        """Tudo o que o "Desfazer cancelamento" faria neste vínculo de titular — nada é gravado.

        {"erro": "" ou a recusa, "cancelamento", "multas" (eventos), "voltam" (vínculos dos
        dependentes), "falecidos" (vínculos que NÃO voltam), "saidas" ({vínculo: exclusão}),
        "consultas" (as que voltam ao convênio), "desmarcadas", "encerrados" (frases),
        "abertos" (frases do que será encerrado agora)}"""
        self.ensure_one()
        v = self.sudo()
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        dados = {"erro": "", "cancelamento": Evento, "multas": Evento, "voltam": v.browse(),
                 "falecidos": v.browse(), "saidas": {}, "consultas": self.env[
                     "gz.clinica.consulta"].sudo(), "desmarcadas": self.env[
                     "gz.clinica.consulta"].sudo(), "encerrados": [], "abertos": []}

        def recusa(texto):
            dados["erro"] = texto
            return dados

        nome = v.paciente_id.name or ""
        if v.tipo_titularidade != "titular":
            return recusa(_("\"Desfazer cancelamento\" é do contrato (o vínculo do titular). Para "
                            "o dependente, use \"Exceções\" → \"Desfazer a saída\"."))
        if v.ativo or v.aguardando_aprovacao:
            return recusa(_("O contrato de %s não está cancelado.") % nome)
        cancelamento = v._gz_cancelamento_vigente()
        if not cancelamento:
            return recusa(_("Não há cancelamento a desfazer no contrato de %(n)s. %(c)s") % {
                "n": nome, "c": _(FRASE_CONTRATO_NOVO)})
        dados["cancelamento"] = cancelamento
        # Integração O5A × O5B: a família que MUDOU de cooperativa continua no contrato novo — o
        # cancelamento do vínculo antigo foi a troca, não um engano. Desfazer aqui religaria a família
        # na cooperativa antiga com o contrato novo ativo.
        if Evento.search_count([("tipo", "=", "troca_convenio"),
                                ("gz_vinculo_anterior_id", "=", v.id)]):
            return recusa(_("A família de %s mudou de cooperativa: o contrato continua no convênio "
                            "novo. Não há o que desfazer aqui.") % nome)
        # o cancelamento tem de ser o ÚLTIMO fato do contrato (a multa vem junto, e uma exclusão
        # tardia do mesmo instante não conta)
        depois = Evento.search([("vinculo_id", "=", v.id), ("id", ">", cancelamento.id),
                                ("tipo", "not in", ("multa", "aceite"))], limit=1)
        if depois:
            return recusa(_("Depois do cancelamento, o contrato de %(n)s teve outro registro "
                            "(%(t)s). %(c)s") % {"n": nome, "t": dict(depois._fields["tipo"]._description_selection(
                                self.env)).get(depois.tipo, depois.tipo),
                                                  "c": _(FRASE_CONTRATO_NOVO)})
        empresa = v.convenio_id.convenio_company_id or self.env.company
        hoje = hoje_da_unidade(self.env, empresa)
        dia = hoje_da_unidade(self.env, empresa, cancelamento.data)
        if (hoje - dia).days > DIAS_DESFAZER_CANCELAMENTO:
            return recusa(_("O cancelamento de %(n)s foi em %(d)s, há mais de %(x)s dias: não se "
                            "desfaz mais. %(c)s") % {
                "n": nome, "d": dia.strftime("%d/%m/%Y"), "x": DIAS_DESFAZER_CANCELAMENTO,
                "c": _(FRASE_CONTRATO_NOVO)})
        if self._gz_tem_falecimento(v.paciente_id):
            return recusa(_("%s tem falecimento informado ou confirmado: o contrato não volta.")
                          % nome)
        # a pessoa já voltou por outro caminho (contrato novo, outra família)
        if v.search_count([("id", "!=", v.id), ("paciente_id", "=", v.paciente_id.id),
                           ("convenio_id", "=", v.convenio_id.id), "|", ("ativo", "=", True),
                           ("aguardando_aprovacao", "=", True)], limit=1):
            return recusa(_("%s já tem outro vínculo neste convênio (contrato novo ou outra "
                            "família): o cancelamento não se desfaz.") % nome)
        # onda 1 (P1/D11): a UC não pode ter outro titular ativo (ou aguardando) no MESMO convênio
        if v.gz_uc_chave and v.search_count([
                ("id", "!=", v.id), ("convenio_id", "=", v.convenio_id.id),
                ("gz_uc_chave", "=", v.gz_uc_chave), ("tipo_titularidade", "=", "titular"),
                "|", ("ativo", "=", True), ("aguardando_aprovacao", "=", True)], limit=1):
            return recusa(_("A UC do contrato de %(n)s já tem outro titular neste convênio: o "
                            "cancelamento não se desfaz. %(c)s") % {"n": nome,
                                                                    "c": _(FRASE_CONTRATO_NOVO)})
        dados["multas"] = Evento.search([
            ("vinculo_id", "=", v.id), ("tipo", "=", "multa"), ("id", ">", cancelamento.id),
            ("anulacao_ids", "=", False)], order="id")
        registro = v.gz_cancelamento_cascata
        if not registro:
            registro = {"dependentes": v._gz_cascata_sem_registro(cancelamento).ids}
        dados["encerrados"] = list(registro.get("encerrados") or [])
        for dep in v.browse(registro.get("dependentes") or []).exists():
            pessoa = dep.paciente_id
            if dep.tipo_titularidade != "dependente" or dep.titular_id != v.paciente_id \
                    or dep.convenio_id != v.convenio_id:
                continue
            if self._gz_tem_falecimento(pessoa):
                dados["falecidos"] |= dep
                continue
            saida = Evento.search([("vinculo_id", "=", dep.id)],
                                  order="data desc, id desc", limit=1)
            if dep.ativo or dep.aguardando_aprovacao or saida.tipo != "exclusao" \
                    or saida.anulacao_ids:
                return recusa(_("%(p)s, que saiu junto no cancelamento, já teve outro registro "
                                "depois dele: o cancelamento não se desfaz. %(c)s") % {
                    "p": pessoa.name or "", "c": _(FRASE_CONTRATO_NOVO)})
            if v.search_count([("id", "!=", dep.id), ("paciente_id", "=", pessoa.id),
                               ("convenio_id", "=", v.convenio_id.id), "|",
                               ("ativo", "=", True), ("aguardando_aprovacao", "=", True)],
                              limit=1):
                return recusa(_("%(p)s, que saiu junto no cancelamento, já entrou noutra família "
                                "(ou noutro contrato) neste convênio: o cancelamento não se "
                                "desfaz. %(c)s") % {"p": pessoa.name or "",
                                                     "c": _(FRASE_CONTRATO_NOVO)})
            dados["voltam"] |= dep
            dados["saidas"][dep.id] = saida
        pessoas = v.paciente_id | dados["voltam"].paciente_id
        Consulta = self.env["gz.clinica.consulta"].sudo()
        dados["consultas"] = Consulta.search([
            ("paciente_id", "in", pessoas.ids), ("estado", "=", "agendada"),
            ("data_hora", ">=", fields.Datetime.now()),
            ("gz_saida_convenio_escolha", "=", "particular"),
            ("gz_saida_convenio_vinculo_id", "=", v.id), ("convenio_id", "=", False)])
        dados["desmarcadas"] = Consulta.search([
            ("gz_saida_convenio_vinculo_id", "=", v.id),
            ("gz_saida_convenio_escolha", "=", "desmarcar")])
        dados["abertos"] = v._gz_abertos_ao_desfazer_cancelamento(cancelamento)
        return dados

    @api.private
    def _gz_cascata_sem_registro(self, cancelamento):
        """O cancelamento feito ANTES do registro da cascata existir (legado): os dependentes desta
        família cuja exclusão (não anulada) foi gravada na MESMA transação do cancelamento — a
        cascata corre dentro da gravação que desliga o titular (`create_date` é o instante da
        transação, igual para os dois)."""
        self.ensure_one()
        saidas = self.env["gz.clinica.vinculo.evento"].sudo().search([
            ("tipo", "=", "exclusao"), ("anulacao_ids", "=", False),
            ("titular_id", "=", self.paciente_id.id), ("convenio_id", "=", self.convenio_id.id),
            ("vinculo_id", "!=", self.id), ("create_date", "=", cancelamento.create_date)])
        return saidas.vinculo_id

    @api.model
    def _gz_tem_falecimento(self, pessoa):
        pessoa = pessoa.sudo()
        return bool(pessoa.falecido or pessoa.data_falecimento
                    or pessoa.gz_falecimento_informado)

    # ── o gancho: cada módulo diz e encerra o que o desfazer torna sem efeito ──
    @api.private
    def _gz_abertos_ao_desfazer_cancelamento(self, cancelamento):
        """Frases do que está aberto POR CAUSA do cancelamento e perde o sentido ao desfazê-lo
        (ex.: o termo de cancelamento esperando a assinatura — a ponte dos termos acrescenta)."""
        self.ensure_one()
        return []

    @api.private
    def _gz_encerrar_ao_desfazer_cancelamento(self, cancelamento, motivo):
        """Encerra o que `_gz_abertos_ao_desfazer_cancelamento` lista (nada se apaga: estado
        final + nota). Devolve frases."""
        self.ensure_one()
        return []

    # ── a janela: "o que vai acontecer" ──────────────────────────────
    @api.private
    def gz_previa_desfazer_cancelamento(self):
        """{"linhas": [frases], "erro": "" ou a recusa} — calculado no servidor, nada é gravado."""
        self.ensure_one()
        self._gz_desfazer_conferir_quem()
        dados = self._gz_desfazer_dados()
        if dados["erro"]:
            return {"linhas": [], "erro": dados["erro"]}
        v = self.sudo()
        cancelamento = dados["cancelamento"]
        dia = agora_da_unidade(self.env, v.convenio_id.convenio_company_id or None,
                               cancelamento.data)
        linhas = [_("O contrato de %(n)s volta: a MESMA adesão (%(a)s), sem taxa, sem prazo de uso "
                    "recomeçando, sem contar como inclusão nem troca.") % {
            "n": v.paciente_id.name or "",
            "a": v.data_adesao.strftime("%d/%m/%Y") if v.data_adesao else "-"}]
        nomes = [n for n in dados["voltam"].paciente_id.mapped("name") if n]
        if nomes:
            linhas.append(_("Voltam junto %(q)s dependente(s) que saíram no cancelamento: "
                            "%(nomes)s.") % {"q": len(nomes), "nomes": ", ".join(nomes)})
        else:
            linhas.append(_("Nenhum dependente saiu junto no cancelamento."))
        if dados["falecidos"]:
            linhas.append(_("NÃO volta (falecimento informado ou confirmado): %s.") % ", ".join(
                dados["falecidos"].paciente_id.mapped("name")))
        for multa in dados["multas"]:
            fatura = multa.fatura_id
            if not fatura or fatura.state == "cancel":
                como = _("sem fatura a estornar")
            elif fatura.state == "draft":
                como = _("a fatura em rascunho é cancelada")
            else:
                como = _("a fatura %s, lançada, recebe a nota de crédito") % (fatura.name or "")
                if fatura.payment_state in ("paid", "in_payment", "partial"):
                    como += _(" (já houve pagamento: o crédito fica para devolver ou compensar)")
            linhas.append(_("A multa de %(v)s é estornada: %(como)s.") % {
                "v": _moeda(multa.valor), "como": como})
        if not dados["multas"]:
            linhas.append(_("Não houve multa no cancelamento."))
        if dados["consultas"]:
            linhas.append(_("%s consulta(s) marcada(s) que tinham virado particular voltam ao "
                            "convênio.") % len(dados["consultas"]))
        if dados["desmarcadas"]:
            linhas.append(_("%s consulta(s) desmarcada(s) no cancelamento NÃO voltam: remarque "
                            "com a família.") % len(dados["desmarcadas"]))
        if dados["encerrados"]:
            linhas.append(_("Encerrados pelo cancelamento, NÃO voltam sozinhos (refaça se for o "
                            "caso): %s.") % "; ".join(dados["encerrados"]))
        if dados["abertos"]:
            linhas.append(_("Perdem o sentido e serão encerrados: %s.") % "; ".join(
                dados["abertos"]))
        linhas.append(_("O cancelamento de %(d)s fica no histórico, anulado, com o seu nome e o "
                        "motivo. Avise a cooperativa, se ela já foi avisada do cancelamento.") % {
            "d": dia.strftime("%d/%m/%Y")})
        return {"linhas": linhas, "erro": ""}

    # ── a ação ───────────────────────────────────────────────────────
    def _gz_desfazer_conferir_quem(self):
        """Só o administrador do sistema (D6; o gestor não), com acesso a este vínculo."""
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("\"Desfazer cancelamento\" é só do administrador do sistema."))
        self.check_access("read")

    @api.private
    def gz_desfazer_cancelamento(self, motivo):
        """Desfaz o cancelamento feito por engano (ver o cabeçalho). Devolve True."""
        self.ensure_one()
        self._gz_desfazer_conferir_quem()
        motivo = " ".join((motivo or "").split())
        if not motivo:
            raise UserError(_("Escreva o motivo."))
        v = self.sudo()
        # a trava da família (onda 1) ANTES de ler quem volta: duas pessoas ao mesmo tempo
        v._gz_travar_familia(v.paciente_id, v.convenio_id)
        dados = v.with_env(self.env)._gz_desfazer_dados()
        if dados["erro"]:
            raise UserError(dados["erro"])
        cancelamento = dados["cancelamento"]
        dia = hoje_da_unidade(self.env, v.convenio_id.convenio_company_id or None,
                              cancelamento.data).strftime("%d/%m/%Y")
        quem = self.env.user.name
        texto = _("Cancelamento de %(d)s desfeito pelo administrador %(q)s: %(m)s") % {
            "d": dia, "q": quem, "m": motivo}
        sistema = v.with_context(gz_transferencia=MARCA)
        # 1. o titular e os dependentes da cascata voltam pela gravação de SISTEMA: sem readesão,
        # sem inclusão, sem taxa, sem troca, sem prazo recomeçando (mesmas datas). A regra da UC
        # (onda 1) e a do falecimento continuam valendo nesta gravação.
        sistema.write({"ativo": True})
        if dados["voltam"]:
            dados["voltam"].with_context(gz_transferencia=MARCA).write({"ativo": True})
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        # 3. nada se apaga: os eventos ficam anulados por eventos novos
        Evento.create({
            "vinculo_id": v.id, "paciente_id": v.paciente_id.id,
            "titular_id": cancelamento.titular_id.id or v.paciente_id.id,
            "convenio_id": v.convenio_id.id, "plano_id": v.plano_id.id or False,
            "tipo": "cancelamento_desfeito", "evento_anulado_id": cancelamento.id,
            "motivo": texto})
        for dep in dados["voltam"]:
            saida = dados["saidas"][dep.id]
            Evento.create({
                "vinculo_id": dep.id, "paciente_id": dep.paciente_id.id,
                "titular_id": saida.titular_id.id or v.paciente_id.id,
                "convenio_id": dep.convenio_id.id, "plano_id": dep.plano_id.id or False,
                "tipo": "exclusao_anulada", "evento_anulado_id": saida.id,
                "motivo": _("Saiu junto no cancelamento do titular; %s") % texto})
            dep.paciente_id.with_context(gz_registro_clinico=True).message_post(
                body=Markup("<p>%s</p>") % (_("Voltou ao convênio com o titular %(t)s: %(x)s") % {
                    "t": v.paciente_id.name or "", "x": texto}),
                subtype_xmlid="mail.mt_note")
        # 2. a multa: estorno + evento anulado
        estornos = []
        for multa in dados["multas"]:
            documento, frase = v._gz_estornar_multa(multa, texto)
            Evento.create({
                "vinculo_id": v.id, "paciente_id": v.paciente_id.id,
                "titular_id": multa.titular_id.id or v.paciente_id.id,
                "convenio_id": v.convenio_id.id, "plano_id": v.plano_id.id or False,
                "tipo": "multa_estornada", "evento_anulado_id": multa.id,
                "valor": multa.valor, "fatura_id": documento.id if documento else False,
                "motivo": "%s — %s" % (frase, texto)})
            estornos.append(frase)
        # 4. as consultas que viraram particular: o `write` de quem voltou já religou
        # (`_gz_religar_consultas_particulares`); aqui só se confere o que ficou
        encerrados = v._gz_encerrar_ao_desfazer_cancelamento(cancelamento, texto)
        partes = [texto]
        if dados["voltam"]:
            partes.append(_("Voltaram junto: %s.") % ", ".join(
                dados["voltam"].paciente_id.mapped("name")))
        partes.extend(estornos)
        if encerrados:
            partes.append(_("Encerrado: %s.") % "; ".join(encerrados))
        if dados["encerrados"]:
            partes.append(_("Não voltaram sozinhos (encerrados pelo cancelamento): %s.")
                          % "; ".join(dados["encerrados"]))
        v.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % " ".join(partes), subtype_xmlid="mail.mt_note")
        return True

    @api.private
    def _gz_estornar_multa(self, multa, texto):
        """(documento, frase): a fatura em rascunho é cancelada; a lançada recebe a nota de crédito
        pelo assistente nativo `account.move.reversal` (o caminho do botão "Estornar" e o que a
        suíte já usa), lançada e conciliada com a fatura em aberto. Sem fatura: (vazio, frase)."""
        self.ensure_one()
        fatura = multa.fatura_id.sudo()
        valor = _moeda(multa.valor)
        if not fatura or fatura.state == "cancel":
            return fatura.browse(), _("Multa de %s anulada (sem fatura a estornar).") % valor
        fatura = fatura.with_company(fatura.company_id)
        if fatura.state == "draft":
            fatura.button_cancel()
            fatura.message_post(body=_("Cancelada: %s") % texto, subtype_xmlid="mail.mt_note")
            return fatura, _("Multa de %(v)s estornada: a fatura %(f)s, em rascunho, foi "
                             "cancelada.") % {"v": valor, "f": fatura.display_name}
        Reversal = self.env["account.move.reversal"].sudo().with_company(fatura.company_id)
        valores = {"journal_id": fatura.journal_id.id}
        if "date" in Reversal._fields:
            valores["date"] = hoje_da_unidade(self.env, fatura.company_id)
        if "reason" in Reversal._fields:
            valores["reason"] = texto[:200]
        assistente = Reversal.with_context(active_model="account.move",
                                           active_ids=fatura.ids).create(valores)
        resultado = assistente.reverse_moves()
        Move = self.env["account.move"].sudo()
        estorno = Move.browse(resultado["res_id"]) if isinstance(resultado, dict) \
            and resultado.get("res_id") else Move.search(
                [("reversed_entry_id", "=", fatura.id)], order="id desc", limit=1)
        if not estorno:
            raise UserError(_("A nota de crédito da multa (%s) não foi criada. Estorne a fatura "
                              "pela tela e tente de novo.") % fatura.display_name)
        if estorno.state == "draft":
            estorno.action_post()
        linhas = (fatura.line_ids | estorno.line_ids).filtered(
            lambda linha: linha.account_id.account_type == "asset_receivable"
            and not linha.reconciled)
        if len(linhas) > 1:
            linhas.reconcile()
        frase = _("Multa de %(v)s estornada: nota de crédito %(e)s da fatura %(f)s.") % {
            "v": valor, "e": estorno.display_name, "f": fatura.display_name}
        if fatura.payment_state in ("paid", "in_payment", "partial"):
            frase += _(" A fatura já tinha pagamento: o crédito fica para devolver ou compensar.")
        return estorno, frase

    # ── o botão ──────────────────────────────────────────────────────
    def action_gz_desfazer_cancelamento(self):
        """Abre a janela "o que vai acontecer" (só o administrador)."""
        self.ensure_one()
        self._gz_desfazer_conferir_quem()
        return {"type": "ir.actions.act_window",
                "res_model": "gz.clinica.vinculo.desfazer.cancelamento.wizard",
                "view_mode": "form", "target": "new", "name": _("Desfazer cancelamento"),
                "context": {"default_vinculo_id": self.id}}
