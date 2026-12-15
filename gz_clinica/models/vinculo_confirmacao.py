# -*- coding: utf-8 -*-
"""Popups S1, S4, S9 e a tarefa do falecimento (D9) — onda 2 do ciclo do contrato, tarefa O2F.

**O pedido do dono (24/11/2026).** "No painel do Odoo, na parte do convênio no cadastro do
paciente, inativar o dependente corta o vínculo. É algo sensível, que dá trabalho para refazer e
deixa rastros, caso feito por engano. [...] mostrar um popup 'Inativar um dependente vai gerar tais
e tais situações, deseja prosseguir? Sim/Não'."

**O desenho (plano §7b).** Na aba Convênio, "Ativo" fica só leitura e cada linha ganha o botão da
intenção: "Tirar do contrato" (S1, dependente ativo), "Incluir de novo" (S4, dependente que saiu),
"Cancelar contrato" (S2, o assistente que já existe) e, para o titular cujo falecimento o gestor
confirmou, "Cancelar por falecimento (sem multa)" (D9). Cada botão abre a janela de confirmação
(`gz.clinica.vinculo.confirmar.wizard`) com "O que vai acontecer" calculado AQUI, no servidor, pelas
mesmas contas da gravação: trocas (`_gz_trocas_no_periodo`), quarentena (`_gz_quarentena_da_volta`),
limite e trocas da entrada (`gz_previa_entrada`, a prévia do balcão), taxa e mensalidade.

**A regra continua no modelo.** "Sim" chama o caminho de sempre: `write({"ativo": ...})` com o
motivo — o evento de exclusão/inclusão, a quarentena, as trocas, a taxa e as travas de falecimento
continuam lá, e a RPC/importação continuam barradas por elas. A janela é só o aviso.

**D9 (falecimento do titular).** Ao CONFIRMAR o falecimento (os dois caminhos do gestor:
`_gz_confirmar_falecimento` e `_gz_registrar_e_confirmar_falecimento`), se a pessoa é titular ativo,
o sistema abre a tarefa "Transferir ou cancelar sem multa" aos gestores de TODAS as unidades onde a
família tem vínculo ou atendimento (`_gz_unidades_da_familia`). O cancelamento por óbito é sem multa
pelo caminho de sistema (`MARCA_ISENCAO`), conferido aqui: só com o falecimento CONFIRMADO.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

from odoo.addons.gz_base import dias_uteis
from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

from .gestor_caixa import TIPO_GESTOR
from .familia_frases import TEXTO_SAIDA_SO_DEPENDENTE, frase_troca_sem_vaga
from .gz_marcas import MARCA
from .vinculo_contrato import MARCA_ISENCAO

#: S3 (D6): a frase da linha do titular encerrado — a mesma da recusa do `write`
FRASE_CONTRATO_NOVO = "Para voltar, faça um 'Contrato novo'"
#: D9: o resumo da tarefa aos gestores (também a chave para não duplicar)
RESUMO_TRANSFERIR_OU_CANCELAR = "Transferir ou cancelar sem multa"
DIAS_UTEIS_TAREFA_OBITO = 5
ACOES = ("saida", "volta", "obito")


def reais(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _falecimento_confirmado(pessoa):
    pessoa = pessoa.sudo()
    return bool(pessoa.falecido or pessoa.data_falecimento)


class PacienteConvenioConfirmacao(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_acao_dica = fields.Char(
        "Como voltar", compute="_compute_gz_acao_dica",
        help="Titular de contrato encerrado: não se religa pela lista (D6). Para voltar, faça um "
             "'Contrato novo' (prazos e permanência recomeçam).")
    gz_paciente_falecido = fields.Boolean(
        "Falecimento confirmado", compute="_compute_gz_paciente_falecido",
        help="O gestor confirmou o falecimento desta pessoa: o contrato dela se cancela sem multa "
             "(ou a família passa a outro titular).")

    @api.depends("ativo", "tipo_titularidade")
    def _compute_gz_acao_dica(self):
        for v in self:
            encerrado = (isinstance(v.id, int) and not v.ativo
                         and v.tipo_titularidade == "titular"
                         and not v.aguardando_aprovacao and v._gz_tem_contrato_anterior())
            v.gz_acao_dica = _("%s (é contrato novo: prazos e permanência recomeçam).") % _(
                FRASE_CONTRATO_NOVO) if encerrado else False

    @api.depends("paciente_id")
    def _compute_gz_paciente_falecido(self):
        for v in self:
            v.gz_paciente_falecido = bool(v.paciente_id) and _falecimento_confirmado(v.paciente_id)

    # ── Botões da lista: abrem a janela de confirmação ──────────────────────────────────────
    def _gz_abrir_confirmacao(self, acao, titulo):
        self.ensure_one()
        self.check_access("read")
        return {"type": "ir.actions.act_window", "res_model": "gz.clinica.vinculo.confirmar.wizard",
                "view_mode": "form", "target": "new", "name": titulo,
                "context": {"default_vinculo_id": self.id, "default_acao": acao}}

    def action_gz_tirar_do_contrato(self):
        """S1: "Tirar do contrato" (dependente ativo) — a janela "O que vai acontecer"."""
        return self._gz_abrir_confirmacao("saida", _("Tirar do contrato"))

    def action_gz_incluir_de_novo(self):
        """S4: "Incluir de novo" (dependente que saiu)."""
        return self._gz_abrir_confirmacao("volta", _("Incluir de novo"))

    def action_gz_cancelar_por_obito(self):
        """D9: "Cancelar por falecimento (sem multa)" (titular com o falecimento confirmado)."""
        return self._gz_abrir_confirmacao("obito", _("Cancelar por falecimento"))

    # ── A prévia: "o que vai acontecer", calculada no servidor ──────────────────────────────
    @api.private
    def gz_previa_confirmacao(self, acao):
        """{"linhas": [frases], "erro": "" ou a recusa} da `acao` ("saida", "volta", "obito") neste
        vínculo, sem gravar. As contas são as da gravação (o `write` confere de novo)."""
        self.ensure_one()
        if acao not in ACOES:
            raise UserError(_("Ação desconhecida."))
        self.check_access("read")
        return getattr(self.sudo(), "_gz_previa_%s" % acao)()

    def _gz_mensalidade_total(self, titular):
        return self.gz_mensalidade_da_familia(titular, self.convenio_id)["total"]

    def _gz_consultas_marcadas(self, pessoas):
        """(quantas, a próxima) consultas agendadas daqui em diante destas pessoas, em toda a rede."""
        Consulta = self.env["gz.clinica.consulta"].sudo()
        dominio = [("paciente_id", "in", pessoas.ids), ("estado", "=", "agendada"),
                   ("data_hora", ">=", fields.Datetime.now())]
        proxima = Consulta.search(dominio, order="data_hora", limit=1)
        return Consulta.search_count(dominio), proxima

    def _gz_frase_consultas(self, pessoas, nome):
        quantas, proxima = self._gz_consultas_marcadas(pessoas)
        if not quantas:
            return ""
        dia = fields.Datetime.context_timestamp(self, proxima.data_hora).strftime("%d/%m/%Y")
        return _("%(n)s consulta(s) marcada(s) de %(nome)s (a próxima em %(dia)s): sem o "
                 "convênio, passam a preço particular ou devem ser desmarcadas.") % {
            "n": quantas, "nome": nome, "dia": dia}

    def _gz_frase_taxa(self, plano):
        taxa = plano.taxa_inclusao_dependente or 0.0
        if not taxa:
            return _("sem taxa de inclusão")
        onde = (_("fatura em rascunho no titular") if plano.cobrar_taxas_em == "recepcao"
                else _("na conta de energia: informar à cooperativa"))
        return _("taxa de inclusão de %(v)s (%(onde)s)") % {"v": reais(taxa), "onde": onde}

    def _gz_frase_inclusao(self, plano):
        """"inclusão com taxa de inclusão de R$ X (…)" ou, com a taxa 0 (o padrão desde 28/11/2026,
        obra 2811), "inclusão sem taxa" — antes saía "inclusão com sem taxa de inclusão"."""
        if not (plano.taxa_inclusao_dependente or 0.0):
            return _("inclusão sem taxa")
        return _("inclusão com %s") % self._gz_frase_taxa(plano)

    def _gz_previa_saida(self):
        """S1: tirar ESTE dependente do contrato."""
        v = self
        if v.tipo_titularidade != "dependente" or not v.ativo:
            return {"linhas": [], "erro": _(TEXTO_SAIDA_SO_DEPENDENTE)}
        nome, titular = v.paciente_id.name, v.titular_id
        hoje = hoje_da_unidade(self.env, v.convenio_id.convenio_company_id or None)
        # Q57 (correção 1 da obra 0512): a saída é a do balcão — o termo de exclusão nasce agora e
        # a pessoa só sai quando o titular assinar (regra do dependente, 05/12)
        linhas = [_("Gera agora o termo de exclusão de %(d)s para %(t)s assinar. %(d)s só sai do "
                    "contrato quando o termo estiver assinado (com o registro no histórico); até "
                    "lá, nada muda. Pedido em %(dia)s.") % {
            "d": nome, "t": titular.name, "dia": hoje.strftime("%d/%m/%Y")}]
        plano = v.plano_id
        if plano:
            agora = fields.Datetime.now()
            do_contrato = v._gz_depois_do_inicio(
                v._gz_inicio_contrato_familia(titular.id, v.convenio_id.id))
            _saidas, trocas = v._gz_trocas_no_periodo(plano, titular, v.convenio_id,
                                                      do_contrato, agora)
            maximo, meses = plano.trocas_max or 0, plano.trocas_periodo_meses
            # S1 (sabatina do dono, 06/12): sem troca no plano, quem entrar no lugar NÃO é
            # recusado — entra como inclusão a mais, com a taxa de inclusão do plano
            if not maximo:
                linhas.append(_(
                    "Conta como troca, e o plano %(p)s não tem troca: nos próximos %(m)s meses quem "
                    "entrar no lugar de %(d)s conta como inclusão a mais, com a taxa de inclusão do "
                    "plano.") % {"p": plano.name, "m": meses, "d": nome})
            elif trocas >= maximo:
                linhas.append(_(
                    "Conta como troca, e a família já usou %(n)s de %(max)s troca(s) nos últimos "
                    "%(m)s meses: quem entrar no lugar de %(d)s até o período virar conta como "
                    "inclusão a mais, com a taxa de inclusão do plano.") % {
                    "n": trocas, "max": maximo, "m": meses, "d": nome})
            else:
                linhas.append(_(
                    "Conta como troca: quem entrar no lugar de %(d)s usa uma troca do plano "
                    "(%(n)s de %(max)s usadas nos últimos %(m)s meses).") % {
                    "d": nome, "n": trocas, "max": maximo, "m": meses})
        antes = v._gz_mensalidade_total(titular)
        depois = max(antes - (v.convenio_id.valor_dependente or 0.0), 0.0)
        if antes:
            linhas.append(_("Mensalidade da família: %(a)s → %(b)s.") % {
                "a": reais(antes), "b": reais(depois)})
        consultas = v._gz_frase_consultas(v.paciente_id, nome)
        if consultas:
            linhas.append(consultas)
        if plano:
            # decisão do dono (24/11 19:09): a quarentena vai a zero nos planos — com 0, o texto
            # não fala em quarentena
            quarentena = plano.quarentena_reinclusao_dias or 0
            if quarentena:
                linhas.append(_(
                    "Para voltar depois: %(inclusao)s, conta como troca, e "
                    "quarentena de %(q)s dias (só a partir de %(dia)s).") % {
                    "inclusao": v._gz_frase_inclusao(plano), "q": quarentena,
                    "dia": fields.Date.add(hoje, days=quarentena).strftime("%d/%m/%Y")})
            else:
                linhas.append(_("Para voltar depois: %s, conta como troca.")
                              % v._gz_frase_inclusao(plano))
        # Q60 (correção 1 da obra 0512): a multa ou a permanência do próprio vínculo (o
        # ex-titular que ficou como dependente) BARRA a saída aqui também, com o texto único
        recusa = v._gz_recusa_saida()
        if recusa:
            return {"linhas": [], "erro": recusa}
        linhas.append(_("Se for engano, o gestor desfaz a saída em \"Exceções\" (Desfazer saída); "
                        "a saída e o desfazer ficam no histórico."))
        return {"linhas": linhas, "erro": ""}

    def _gz_previa_volta(self):
        """S4: incluir de novo ESTE dependente que saiu."""
        v = self
        if v.tipo_titularidade != "dependente" or v.ativo or v.aguardando_aprovacao:
            return {"linhas": [], "erro": _(
                "Só um dependente que saiu volta por \"Incluir de novo\".")}
        nome, titular = v.paciente_id.name, v.titular_id
        do_titular = v.search([("paciente_id", "=", titular.id),
                               ("convenio_id", "=", v.convenio_id.id),
                               ("tipo_titularidade", "=", "titular"),
                               ("ativo", "=", True)], limit=1)
        if not do_titular:
            return {"linhas": [], "erro": _(
                "O contrato de %(t)s neste convênio não está ativo: %(d)s não volta para ele. "
                "Inclua %(d)s no contrato ativo da família (ou num contrato novo).") % {
                "t": titular.name, "d": nome}}
        if v._gz_tem_falecimento(v.paciente_id):
            return {"linhas": [], "erro": v._gz_frase_falecido(v.paciente_id)}
        if v._gz_tem_falecimento(titular):
            return {"linhas": [], "erro": v._gz_frase_titular_falecido(titular)}
        # Q50 (obra 0512): quando a saída pode ser DESFEITA pelo gestor (ela é o último fato do
        # contrato da pessoa), esse é o caminho apontado EM PRIMEIRO LUGAR — com o porquê
        dica = v._gz_frase_desfazer_saida()
        plano = do_titular.plano_id
        agora = fields.Datetime.now()
        do_contrato = v._gz_depois_do_inicio(
            v._gz_inicio_contrato_familia(titular.id, v.convenio_id.id))
        quarentena = v._gz_quarentena_da_volta(plano, titular, do_contrato, agora)
        if quarentena:
            saiu_local, volta = quarentena
            erro = _(
                "%(d)s saiu desta família em %(saida)s e está na quarentena do plano: só pode "
                "voltar a partir de %(volta)s. Só o administrador abre exceção (com motivo); se a "
                "saída foi engano, o gestor a desfaz em \"Exceções\".") % {
                "d": nome, "saida": saiu_local.strftime("%d/%m/%Y"),
                "volta": volta.strftime("%d/%m/%Y")}
            return {"linhas": [], "erro": "%s\n\n%s" % (dica, erro) if dica else erro}
        previa = do_titular.gz_previa_entrada(saem=0, entram=1)
        if previa["erro"]:
            return {"linhas": [], "erro": "%s\n\n%s" % (dica, previa["erro"]) if dica
                    else previa["erro"]}
        linhas = [dica] if dica else []
        linhas.append(_("%(d)s volta ao contrato de %(t)s hoje: o prazo de uso do desconto "
                        "recomeça do zero.") % {"d": nome, "t": titular.name})
        if plano:
            frase = v._gz_frase_inclusao(plano)
            linhas.append("%s%s." % (frase[:1].upper(), frase[1:]))
            _saidas, trocas = v._gz_trocas_no_periodo(plano, titular, v.convenio_id,
                                                      do_contrato, agora)
            if previa["trocas"]:
                linhas.append(_(
                    "Conta como troca (no lugar de quem saiu): %(n)s de %(max)s usadas nos "
                    "últimos %(m)s meses, com esta.") % {
                    "n": trocas + previa["trocas"], "max": plano.trocas_max or 0,
                    "m": plano.trocas_periodo_meses})
            elif previa.get("a_mais"):
                # S1: no lugar de quem saiu, sem troca no plano — entra a mais, com a taxa
                linhas.append(frase_troca_sem_vaga(trocas, plano.trocas_max or 0,
                                                   plano.trocas_periodo_meses,
                                                   plano.taxa_inclusao_dependente))
            else:
                linhas.append(_("Entra a mais na família (não gasta troca)."))
            if plano.quarentena_reinclusao_dias:
                linhas.append(_("Se sair de novo, a quarentena de %s dias recomeça.")
                              % plano.quarentena_reinclusao_dias)
        antes = v._gz_mensalidade_total(titular)
        if antes:
            linhas.append(_("Mensalidade da família: %(a)s → %(b)s.") % {
                "a": reais(antes), "b": reais(antes + (v.convenio_id.valor_dependente or 0.0))})
        return {"linhas": linhas, "erro": ""}

    def _gz_frase_desfazer_saida(self):
        """Q50: a frase que aponta o "Desfazer a saída" do gestor quando ele é possível
        (`_gz_saida_desfazivel`), ou ""."""
        self.ensure_one()
        saida = self._gz_saida_desfazivel()
        if not saida:
            return ""
        dia = hoje_da_unidade(self.env, self.convenio_id.convenio_company_id or None, saida.data)
        return _("Se a saída de %(d)s em %(dia)s foi engano, o caminho é \"Desfazer a saída\" "
                 "(o gestor, em \"Exceções\"): %(d)s volta como se não tivesse saído — sem taxa, "
                 "sem gastar troca e sem recomeçar o prazo de uso do desconto. \"Incluir de "
                 "novo\" é uma entrada nova.") % {"d": self.paciente_id.name,
                                                  "dia": dia.strftime("%d/%m/%Y")}

    def _gz_frases_desfazer_saida(self, pessoas):
        """Q50 no "Incluir dependente" (correção 1 da obra 0512, REV-2): do vínculo do TITULAR,
        para cada uma das `pessoas` (res.partner) que voltam e já SAÍRAM desta família, a frase de
        `_gz_frase_desfazer_saida` (a mesma do "Incluir de novo" do backend) quando o "Desfazer a
        saída" é possível. Lista de frases (vazia quando nenhuma)."""
        self.ensure_one()
        if not pessoas:
            return []
        saidos = self.sudo().search([
            ("paciente_id", "in", pessoas.ids), ("convenio_id", "=", self.convenio_id.id),
            ("tipo_titularidade", "=", "dependente"), ("titular_id", "=", self.paciente_id.id),
            ("ativo", "=", False)], order="id desc")
        frases = []
        for pessoa in pessoas:
            vinculo = saidos.filtered(lambda v, p=pessoa: v.paciente_id == p)[:1]
            frase = vinculo._gz_frase_desfazer_saida() if vinculo else ""
            if frase:
                frases.append(frase)
        return frases

    def _gz_previa_obito(self):
        """D9: cancelar sem multa o contrato do titular cujo falecimento o gestor confirmou."""
        v = self
        if v.tipo_titularidade != "titular" or not v.ativo:
            return {"linhas": [], "erro": _("Só o contrato ativo de um titular se cancela aqui.")}
        if not _falecimento_confirmado(v.paciente_id):
            return {"linhas": [], "erro": _(
                "O falecimento de %s não está confirmado pelo gestor: o cancelamento sem multa "
                "por falecimento depende da confirmação (\"Confirmar falecimento\" no cadastro). "
                "Sem ela, use \"Cancelar contrato\".") % v.paciente_id.name}
        nome = v.paciente_id.name
        deps = v._gz_vinculos_familia(v.paciente_id, v.convenio_id).sudo()
        linhas = [_("O contrato de %(t)s (%(c)s) encerra por falecimento, SEM multa (o falecimento "
                    "foi confirmado pelo gestor em %(dia)s).") % {
            "t": nome, "c": v.convenio_id.name,
            "dia": (v.paciente_id.data_falecimento or hoje_da_unidade(self.env)).strftime("%d/%m/%Y")}]
        if deps:
            linhas.append(_(
                "Saem junto: %(nomes)s. Para a família CONTINUAR (sem recomeçar prazos), use antes "
                "\"Transferir titularidade\" para um deles.") % {
                "nomes": ", ".join(deps.mapped("paciente_id.name"))})
        else:
            linhas.append(_("Não há dependentes ativos na família."))
        consultas = v._gz_frase_consultas(deps.paciente_id, _("da família")) if deps else ""
        if consultas:
            linhas.append(consultas)
        linhas.append(_("Fica no histórico (evento de cancelamento: \"falecimento do titular, sem "
                        "multa\"). Avise a cooperativa."))
        return {"linhas": linhas, "erro": ""}

    # ── "Sim, prosseguir": o caminho de sempre ──────────────────────────────────────────────
    @api.private
    def gz_tirar_dependente(self, motivo=None):
        """S1 → Q57 (correção 1 da obra 0512): "Tirar do contrato" no backend PEDE a saída pelo
        mesmo caminho do balcão — gera o termo de exclusão (`_gz_pedir_saida_por_termo`) e o
        dependente só sai quando o titular assinar (o efeito do termo grava o evento de exclusão).
        A prévia (recusas, Q60 inclusive) é conferida antes. Devolve o termo."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "Tirar do contrato")
        self.ensure_one()
        self.check_access("write")
        erro = self.gz_previa_confirmacao("saida")["erro"]
        if erro:
            raise UserError(erro)
        return self._gz_pedir_saida_por_termo(motivo)

    def _gz_pedir_saida_por_termo(self, motivo=None):
        """Q57: gera o termo de exclusão deste dependente (o titular assina; a saída vale na
        assinatura). Ponto de despacho: o módulo da Gestão de Contratos (`gz_portal_recepcao`)
        implementa com o termo do balcão. Sem ele, ninguém sai sem termo: recusa."""
        raise UserError(_("A saída do dependente é feita com o termo de exclusão assinado pelo "
                          "titular, e o módulo dos termos não está instalado. Fale com o "
                          "administrador."))

    @api.private
    def gz_incluir_de_novo(self):
        """S4: a volta pelo caminho de sempre — o `write` faz a reinclusão (quarentena, limite,
        trocas, taxa, falecimento): o que a prévia mostrou é conferido de novo na gravação."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "Incluir de novo")
        self.ensure_one()
        self.check_access("write")
        if self.tipo_titularidade != "dependente" or self.ativo:
            raise UserError(_("Só um dependente que saiu volta por \"Incluir de novo\"."))
        self.write({"ativo": True})
        return True

    @api.private
    def gz_cancelar_por_obito(self, motivo=None):
        """D9: cancela sem multa o contrato do titular com o falecimento CONFIRMADO. A isenção é do
        SERVIDOR (`MARCA_ISENCAO`, a sentinela): a condição (falecimento confirmado — só o gestor
        confirma) é conferida aqui, antes do `sudo`."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "Cancelar por falecimento")
        self.ensure_one()
        self.check_access("write")
        erro = self.gz_previa_confirmacao("obito")["erro"]
        if erro:
            raise UserError(erro)
        pessoa = self.paciente_id.sudo()
        texto = _("Falecimento do titular %(n)s (confirmado; data: %(d)s) — sem multa") % {
            "n": pessoa.name, "d": pessoa.data_falecimento.strftime("%d/%m/%Y")
            if pessoa.data_falecimento else "?"}
        if motivo:
            texto = "%s. %s" % (texto, motivo)
        self.sudo().with_context(**{MARCA_ISENCAO: MARCA}).gz_cancelar_contrato(
            texto, isentar_multa=True)
        return True


class ResPartnerFalecimentoFamilia(models.Model):
    _inherit = "res.partner"

    # ── S9: a janela antes de "Confirmar falecimento" ───────────────────────────────────────
    def action_gz_confirmar_falecimento_previa(self):
        """S9: "Confirmar falecimento" abre antes a janela "O que vai acontecer" (o gestor)."""
        self.ensure_one()
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("admin",), "Confirmar falecimento")
        self.check_access("read")
        return {"type": "ir.actions.act_window",
                "res_model": "gz.clinica.falecimento.confirmar.wizard",
                "view_mode": "form", "target": "new", "name": _("Confirmar falecimento"),
                "context": {"default_partner_id": self.id}}

    @api.private
    def gz_previa_falecimento(self):
        """As frases de "o que vai acontecer" ao confirmar o falecimento desta pessoa."""
        self.ensure_one()
        self.check_access("read")
        pessoa = self.sudo()
        nome = pessoa.name
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        linhas = [
            _("As mensagens para %s param em toda a rede (WhatsApp, e-mail, lembretes e "
              "cobranças), em todas as unidades.") % nome,
            _("Nenhum contrato novo para %s: não entra em convênio, nem como titular, nem como "
              "dependente.") % nome,
        ]
        for v in Vinculo.search([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                 ("tipo_titularidade", "=", "titular")]):
            deps = Vinculo._gz_vinculos_familia(pessoa, v.convenio_id)
            unidades = pessoa._gz_unidades_da_familia(v)
            # RA-9/REV-10 (correção 2 da obra 0512): só ADULTO assume (Q47, a regra do núcleo);
            # sem adulto na família, a frase fala só em cancelar sem multa
            empresa = v._gz_empresa_da_regra()
            adultos = deps.filtered(lambda d: Vinculo._gz_e_adulto(d.paciente_id, empresa))
            if adultos:
                linhas.append(_(
                    "%(n)s é titular do contrato %(c)s: a família de %(q)s dependente(s) (%(nomes)s) "
                    "precisa transferir a titularidade a um adulto ou cancelar sem multa. A tarefa "
                    "\"%(r)s\" vai para os gestores de: %(u)s.") % {
                    "n": nome, "c": v.convenio_id.name, "q": len(deps),
                    "nomes": ", ".join(deps.mapped("paciente_id.name")),
                    "r": _(RESUMO_TRANSFERIR_OU_CANCELAR),
                    "u": ", ".join(unidades.mapped("name"))})
            elif deps:
                linhas.append(_(
                    "%(n)s é titular do contrato %(c)s: a família de %(q)s dependente(s) (%(nomes)s) "
                    "não tem adulto para assumir, e o contrato precisa ser cancelado sem multa "
                    "(\"Cancelar por falecimento\"). A tarefa \"%(r)s\" vai para os gestores de: "
                    "%(u)s.") % {
                    "n": nome, "c": v.convenio_id.name, "q": len(deps),
                    "nomes": ", ".join(deps.mapped("paciente_id.name")),
                    "r": _(RESUMO_TRANSFERIR_OU_CANCELAR),
                    "u": ", ".join(unidades.mapped("name"))})
            else:
                linhas.append(_(
                    "%(n)s é titular do contrato %(c)s, sem dependentes: o contrato precisa ser "
                    "cancelado sem multa. A tarefa \"%(r)s\" vai para os gestores de: %(u)s.") % {
                    "n": nome, "c": v.convenio_id.name, "r": _(RESUMO_TRANSFERIR_OU_CANCELAR),
                    "u": ", ".join(unidades.mapped("name"))})
        for v in Vinculo.search([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                 ("tipo_titularidade", "=", "dependente")]):
            linhas.append(_(
                "%(n)s é dependente no contrato de %(t)s (%(c)s): tire do contrato pela aba "
                "Convênio (\"Tirar do contrato\").") % {
                "n": nome, "t": v.titular_id.name, "c": v.convenio_id.name})
        consultas = Vinculo._gz_frase_consultas(pessoa, nome)
        if consultas:
            linhas.append(consultas)
        linhas.append(_("Fica no histórico do contato. Se for engano, o gestor desfaz (\"Desfazer "
                        "o falecimento\")."))
        return linhas

    # ── D9: a tarefa "Transferir ou cancelar sem multa" ─────────────────────────────────────
    def _gz_unidades_da_familia(self, vinculo):
        """As unidades (empresas) onde a família deste contrato tem vínculo ou atendimento.

        No 19 o vínculo não tem empresa: a unidade vem (1) da "Filial que atende" do convênio
        (`convenio_company_id`), (2) das consultas (não canceladas) do titular e dos dependentes
        ativos, (3) da empresa dos cadastros deles e (4) da unidade onde o falecimento foi
        informado. Sem nenhuma (convênio válido em todas e família sem atendimento), as cinco
        unidades: ninguém fica sem saber."""
        self.ensure_one()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        pessoas = self.sudo() | Vinculo._gz_vinculos_familia(
            self, vinculo.convenio_id).sudo().paciente_id
        unidades = vinculo.sudo().convenio_id.convenio_company_id
        grupos = self.env["gz.clinica.consulta"].sudo()._read_group(
            [("paciente_id", "in", pessoas.ids), ("estado", "!=", "cancelada")],
            groupby=["company_id"])
        for (empresa,) in grupos:
            unidades |= empresa
        unidades |= pessoas.company_id | self.sudo().gz_falecimento_unidade_id
        return unidades or self.env["res.company"].sudo().search([])

    def _gz_falecimento_tarefa_familia(self, autor):
        """D9: o titular ativo cujo falecimento foi CONFIRMADO → a tarefa "Transferir ou cancelar
        sem multa" aos gestores de todas as unidades da família (uma por pessoa, sem repetir)."""
        self.ensure_one()
        pessoa = self.sudo()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        titulares = Vinculo.search([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                    ("tipo_titularidade", "=", "titular")])
        if not titulares:
            return 0
        resumo = _(RESUMO_TRANSFERIR_OU_CANCELAR)
        responsaveis = self.env["res.users"]
        partes = []
        for v in titulares:
            unidades = pessoa._gz_unidades_da_familia(v)
            for unidade in unidades:
                responsaveis |= unidade._gz_contato_responsaveis()
            deps = Vinculo._gz_vinculos_familia(pessoa, v.convenio_id)
            partes.append(_(
                "Contrato %(c)s: %(q)s dependente(s)%(nomes)s. Unidades: %(u)s.") % {
                "c": v.convenio_id.name, "q": len(deps),
                "nomes": (" (%s)" % ", ".join(deps.mapped("paciente_id.name"))) if deps else "",
                "u": ", ".join(unidades.mapped("name"))})
        texto = _(
            "O falecimento de %(n)s foi confirmado por %(a)s, e ele(a) é titular de contrato "
            "ativo. A mensalidade segue na UC de quem faleceu até alguém decidir.\n%(partes)s\n"
            "Na aba Convênio do cadastro: \"Transferir titularidade\" para um dependente (a "
            "família continua, sem recomeçar prazos) ou \"Cancelar por falecimento (sem "
            "multa)\".") % {"n": pessoa.name, "a": autor.name, "partes": "\n".join(partes)}
        prazo = dias_uteis.somar_dias_uteis(hoje_da_unidade(self.env), DIAS_UTEIS_TAREFA_OBITO)
        abertas = pessoa.activity_ids.filtered(lambda a: a.summary == resumo).mapped("user_id")
        criadas = 0
        for usuario in responsaveis - abertas:
            pessoa.activity_schedule(TIPO_GESTOR, date_deadline=prazo,
                                     summary=resumo, note=plaintext2html(texto),
                                     user_id=usuario.id)
            criadas += 1
        if criadas:
            pessoa.with_context(gz_registro_clinico=True).message_post(
                body=Markup("<p>%s</p>") % _(
                    "Tarefa \"%(r)s\" aberta para %(q)s gestor(es) (D9).") % {
                    "r": resumo, "q": criadas},
                subtype_xmlid="mail.mt_note")
        return criadas

    def _gz_confirmar_falecimento(self, autor, data=None):
        ja_confirmado = _falecimento_confirmado(self)
        resultado = super()._gz_confirmar_falecimento(autor, data=data)
        if not ja_confirmado and _falecimento_confirmado(self):
            self._gz_falecimento_tarefa_familia(autor)
        return resultado

    def _gz_registrar_e_confirmar_falecimento(self, data, autor, unidade, certidao=None):
        resultado = super()._gz_registrar_e_confirmar_falecimento(
            data, autor, unidade, certidao=certidao)
        self._gz_falecimento_tarefa_familia(autor)
        return resultado
