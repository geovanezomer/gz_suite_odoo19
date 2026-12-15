# -*- coding: utf-8 -*-
"""Termos da clínica: dados do convênio no texto, anexos gerados e o
registro do termo assinado. O termo nunca muda o convênio — a operação já
aconteceu na recepção; a assinatura é a prova. Adesão assinada registra
o aceite do contrato."""
import re

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_base.models.gz_extensao import gz_despacho
from odoo.addons.gz_contratos.models.contrato import GzDados, _documento_br

EFEITOS = [("adesao", "Adesão do titular"),
           ("inclusao", "Inclusão de dependentes"),
           ("exclusao", "Exclusão de dependentes"),
           ("cancelamento", "Cancelamento do titular"),
           # FR3 (22/10/2026, D-R4): o aditivo de dados (models/aditivo.py)
           ("aditivo", "Aditivo de dados do titular e dos dependentes")]


def _moeda(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _data(valor):
    return valor.strftime("%d/%m/%Y") if valor else ""


#: Obra 2811 (D2, dono 28/11): taxa de adesão e de inclusão = 0 em todos os planos. Com taxa
#: zero, o termo não diz "R$ 0,00": diz "sem taxa", e a frase que só existe para cobrar a taxa
#: some. Os modelos publicados (produção) escrevem a taxa de três jeitos; o texto gravado do
#: modelo não muda, só o que sai no termo novo (o termo já gerado fica como foi assinado).
SEM_TAXA = "sem taxa"
_RS = r"R\$(?:\s|&nbsp;|\xa0)*"
_TAXA_ADESAO = r"\{\{\s*plano\.taxa_adesao\s*\}\}"
_TAXA_INCLUSAO = r"\{\{\s*plano\.taxa_inclusao\s*\}\}"
#: "Taxas: adesão R$ {{a}}; inclusão de dependente R$ {{i}}." com as duas zero
_FRASE_TAXAS = re.compile(r"adesão\s+%s%s\s*;\s*inclusão de dependente\s+%s%s" % (
    _RS, _TAXA_ADESAO, _RS, _TAXA_INCLUSAO))
#: "Taxa por inclusão: R$ {{i}} [por dependente]." com a de inclusão zero
_FRASE_INCLUSAO = re.compile(r"Taxa por inclusão:\s*%s%s(?:\s+por dependente)?\.\s?" % (
    _RS, _TAXA_INCLUSAO))
_SO_ADESAO = re.compile(_RS + _TAXA_ADESAO)
_SO_INCLUSAO = re.compile(_RS + _TAXA_INCLUSAO)


def _taxa(valor):
    """"R$ 50,00" ou, com taxa zero, "sem taxa" (a ficha das condições do plano)."""
    return "R$ %s" % _moeda(valor) if valor else SEM_TAXA


def texto_sem_taxa_zero(html, taxa_adesao, taxa_inclusao):
    """O texto do modelo com as taxas zero ditas como "sem taxa", ANTES de renderizar (a troca é
    no `{{ }}` com o "R$" na frente, então vale para qualquer valor de taxa e não toca em outro
    "R$"). Com taxa maior que zero, o texto volta igual."""
    if not html or (taxa_adesao and taxa_inclusao):
        return html
    texto = str(html)
    if not taxa_adesao and not taxa_inclusao:
        texto = _FRASE_TAXAS.sub("sem taxa de adesão nem de inclusão de dependente", texto)
    if not taxa_inclusao:
        texto = _FRASE_INCLUSAO.sub("", texto)
        texto = _SO_INCLUSAO.sub(SEM_TAXA, texto)
    if not taxa_adesao:
        texto = _SO_ADESAO.sub(SEM_TAXA, texto)
    return Markup(texto) if isinstance(html, Markup) else texto


class GzContratoTipoClinica(models.Model):
    _inherit = "gz.contrato.tipo"

    efeito = fields.Selection(
        selection_add=EFEITOS,
        ondelete={chave: "set default" for chave, _r in EFEITOS})


class GzContratoAnexoClinica(models.Model):
    _inherit = "gz.contrato.modelo.anexo"

    gerador = fields.Selection(selection_add=[
        ("grupo_familiar", "Gerado: grupo familiar (uma ficha por pessoa)"),
        ("condicoes_plano", "Gerado: condições do plano congeladas"),
        ("aditivo_mudancas", "Gerado: o que o aditivo muda (antes → depois)"),
    ], ondelete={"grupo_familiar": "set default",
                 "condicoes_plano": "set default", "aditivo_mudancas": "set default"})


class GzContratoClinica(models.Model):
    _inherit = "gz.contrato"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", string="Convênio do titular",
        domain="[('tipo_titularidade', '=', 'titular')]", tracking=True,
        help="Vínculo do titular com o convênio: de onde vêm plano, UC e "
             "família, e onde o efeito é aplicado.")
    dependente_vinculo_ids = fields.Many2many(
        "gz.clinica.paciente.convenio", "gz_contrato_dependente_rel",
        "contrato_id", "vinculo_id", string="Dependentes do contrato",
        help="Inclusão: dependentes aguardando contrato (convênio inativo). "
             "Exclusão: dependentes ativos que saem.")
    data_efeito = fields.Date(
        help="Cancelamento: data em que vale. Em branco, vale na data da "
             "última assinatura.")
    # O domínio na TELA só enxerga ids, não campos do vínculo: o titular
    # precisa estar num campo próprio para filtrar os dependentes.
    titular_partner_id = fields.Many2one(
        related="vinculo_id.paciente_id", string="Titular",
        help="Titular do convênio.")

    CAMPOS_DO_TEXTO = {"tipo_id", "versao_id", "company_id", "data_documento",
                       "parte_ids", "vinculo_id", "dependente_vinculo_ids",
                       "data_efeito"}

    def _gz_tipo_atividade(self):
        """Obra 2811 (F2.1, ENG-3/ODO-1): a tarefa do termo (assinatura vencida, efeito
        pendente) é do gestor — cai na caixa "Para o gestor" (`TIPO_GESTOR`), com as outras do
        ciclo do contrato. O `gz_contratos` é genérico e fica no "A fazer"."""
        return TIPO_GESTOR

    @gz_despacho
    def _gz_responsaveis_atividade(self):
        """Obra 0512 (Q46; correção 1, REV-Q58): quem recebe a tarefa do termo ligado a um vínculo do
        convênio ("Assinatura vencida", "Contrato assinado: efeito pendente") é a REGRA ÚNICA da
        unidade do vínculo (`res.company._gz_contato_responsaveis`, gz_clinica) — a mesma das
        outras tarefas da caixa "Para o gestor" — com UMA tarefa para CADA responsável, como as do
        núcleo (falecimento, troca). Sem vínculo, ou convênio sem unidade: o padrão do
        `gz_contratos` (`super`). Despacho (`@gz_despacho`): cada módulo trata o SEU caso e passa
        o resto adiante; o erro sobe."""
        self.ensure_one()
        contrato = self.sudo()
        vinculo = (contrato.vinculo_id or contrato.dependente_vinculo_ids)[:1]
        unidade = vinculo.convenio_id.convenio_company_id
        if unidade:
            usuarios = unidade._gz_contato_responsaveis()
            if usuarios:
                return usuarios.with_env(self.env)
        return super()._gz_responsaveis_atividade()

    # ── dados para o texto: os mesmos nomes das minutas ──────────────
    def _gz_documentos_publicos(self):
        """Versão vigente dos Termos e da Política, para o termo registrar
        exatamente o que o titular aceitou."""
        icp = self.env["ir.config_parameter"].sudo()
        dados = {}
        for tipo in ("termos", "privacidade"):
            pagina = self.env["website.page"].sudo().browse(int(
                icp.get_param("gz_clinica.pagina_%s_id" % tipo) or 0)).exists()
            revisao = pagina.gz_revisao_vigente() if pagina else False
            dados[tipo] = GzDados(tipo, {
                "versao": revisao.versao if revisao else "-",
                "revisado_em": _data(revisao.revisado_em) if revisao else "-",
                "url": (pagina.get_base_url() + pagina.url) if pagina else "-",
            })
        return dados

    def _gz_dados_extras(self):
        dados = super()._gz_dados_extras()
        dados.update(self._gz_documentos_publicos())
        v = self.vinculo_id
        if not v:
            return dados
        plano, convenio, uc = v.plano_id, v.convenio_id, v.uc_id
        rotulo_multa = dict(plano._fields["multa_modelo"].selection).get(
            plano.multa_modelo, "") if plano else ""
        if plano.multa_modelo == "proporcional":
            multa_valor = "%s%%" % _moeda(plano.multa_percentual).replace(
                ",00", "")
            multa_desc = _("%s das mensalidades restantes até o fim da "
                           "permanência") % multa_valor
        elif plano.multa_modelo == "fixa":
            multa_valor = "R$ %s" % _moeda(plano.multa_valor_fixo)
            multa_desc = multa_valor
        else:
            multa_valor, multa_desc = "-", _("sem multa")
        dados["titular"] = self._gz_dados_parceiro(
            "titular", v.paciente_id,
            {"nascimento": _data(v.paciente_id.data_nascimento)})
        dados["plano"] = GzDados("plano", {
            "nome": plano.name,
            "mensalidade_titular": _moeda(convenio.valor_mensalidade),
            "mensalidade_dependente": _moeda(convenio.valor_dependente),
            "taxa_adesao": _moeda(plano.taxa_adesao),
            "taxa_inclusao": _moeda(plano.taxa_inclusao_dependente),
            "permanencia_meses": plano.permanencia_meses,
            "multa_modelo": rotulo_multa, "multa_valor": multa_valor,
            "multa_descricao": multa_desc,
            "limite_dependentes": plano.dependentes_max or _("sem limite"),
            "trocas_max": plano.trocas_max,
            "trocas_periodo_meses": plano.trocas_periodo_meses,
            "quarentena_dias": plano.quarentena_reinclusao_dias,
            "teto_incluidos_mes": plano.teto_incluidos_mes or _("sem teto"),
            "limite_faltas": plano.faltas_max or _("sem limite"),
            "periodo_faltas_dias": plano.faltas_periodo_dias,
            "limite_agendamentos": plano.consultas_futuras_max or
            _("sem limite"),
        })
        dados["uc"] = GzDados("uc", {
            "numero": uc.numero or v.numero_identificacao,
            "titular_nome": uc.consumidor or v.paciente_id.name,
            "endereco": uc.bairro or v.paciente_id.street,
            "cidade": uc.municipio or v.paciente_id.city,
            "uf": v.paciente_id.state_id.code,
        })
        dados["cooperativa"] = GzDados("cooperativa", {
            "nome": uc.cooperativa_id.name or convenio.name})
        multa, meses = v.gz_calcular_multa(self.data_efeito)
        dados["multa"] = GzDados("multa", {"valor": _moeda(multa),
                                           "meses_restantes": meses})
        return dados

    def _gz_renderizar(self, html):
        """Obra 2811 (D2): taxa zero sai "sem taxa" no texto do termo (`texto_sem_taxa_zero`)."""
        plano = self.vinculo_id.plano_id
        if plano:
            html = texto_sem_taxa_zero(html, plano.taxa_adesao,
                                       plano.taxa_inclusao_dependente)
        return super()._gz_renderizar(html)

    def _gz_dados(self):
        """Completa os pacotes `contrato` e `empresa` do núcleo.

        Feito AQUI, depois de o núcleo montar os dados — e não em
        `_gz_dados_extras`, que recebe só os pacotes NOVOS: lá, `contrato`
        e `empresa` ainda não existem (KeyError em produção, 25/09/2026).
        """
        dados = super()._gz_dados()
        v = self.vinculo_id
        if not v:
            return dados
        familia = self.env["gz.clinica.paciente.convenio"].sudo(
            ).gz_mensalidade_da_familia(v.paciente_id, v.convenio_id)
        dados["contrato"].update({
            "data_adesao": _data(v.data_adesao),
            "permanencia_ate": _data(v.gz_permanencia_ate),
            "mensalidade_total": _moeda(familia.get("total")),
            "total_pessoas": len(familia.get("pessoas") or []),
            "aceite_registrado": _("Sim") if v.aceite_estado == "aceito"
            else _("Não"),
            "aceite_meio": dict(v._fields["aceite_metodo"].selection).get(
                v.aceite_metodo, "-"),
        })
        dados["empresa"].update({"tolerancia_falta_horas":
                                 self.company_id.gz_falta_tolerancia_horas})
        return dados

    def _gz_precisa_convenio(self):
        """O contrato lê dados da clínica? (efeito, anexo ou campo)"""
        self.ensure_one()
        if self.efeito in dict(EFEITOS):
            return True
        versao = self.versao_id
        if versao.anexo_ids.filtered(lambda a: a.gerador in (
                "grupo_familiar", "condicoes_plano")):
            return True
        textos = str(versao.corpo or "") + "".join(
            str(a.corpo or "") for a in versao.anexo_ids)
        return bool(re.search(
            r"\{\{\s*(titular|plano|uc|cooperativa|multa)\.", textos))

    def _gz_validar_partes(self):
        """Liga o convênio do titular SOZINHO quando dá para deduzir.

        Criado pelo menu Contratos, o contrato nascia sem convênio, e a
        geração esbarrava no texto e depois no anexo, cada um com uma
        mensagem (25/09/2026). Agora: contratante com UM convênio de
        titular → ligado e registrado; nenhum ou vários → uma mensagem só,
        no começo, dizendo o que fazer.
        """
        super()._gz_validar_partes()
        if self.vinculo_id or not self._gz_precisa_convenio():
            return
        contratante = self.parte_ids.filtered(
            lambda p: p.papel == "contratante")[:1]
        if not contratante.partner_id:
            raise UserError(_(
                "Este contrato usa dados do convênio do titular, e o "
                "contratante \"%s\" não está ligado a um paciente. Na aba "
                "Partes, escolha o CONTATO do titular na linha do contratante "
                "— ou crie o contrato pelo botão \"Criar contrato\" na ficha "
                "do paciente.") % contratante.nome)
        dominio = [("paciente_id", "=", contratante.partner_id.id),
                   ("tipo_titularidade", "=", "titular")]
        if self.efeito != "adesao":  # na adesão, pode ser readesão
            dominio.append(("ativo", "=", True))
        vinculos = self.env["gz.clinica.paciente.convenio"].sudo().search(
            dominio)
        if len(vinculos) == 1:
            # FE2 (E1-3): o caminho interno do contrato é `sudo` + a marca (`_gz_interno`).
            self._gz_interno().write({"vinculo_id": vinculos.id})
            self.message_post(body=_(
                "Convênio do titular ligado automaticamente: %s.")
                % vinculos.display_name)
            return
        if not vinculos:
            raise UserError(_(
                "%s não é titular de nenhum convênio ativo. Confira o "
                "cadastro do paciente (aba Convênio) antes de gerar o "
                "contrato.") % contratante.partner_id.name)
        raise UserError(_(
            "%s é titular de mais de um convênio. Escolha qual em "
            "\"Convênio do titular\", no contrato.")
            % contratante.partner_id.name)

    def _gz_dica_ausentes(self, faltam):
        grupos = {"titular", "plano", "uc", "cooperativa", "multa"}
        if not self.vinculo_id and any(
                f.split(".")[0] in grupos for f in faltam):
            return _(
                "Estes dados vêm do CONVÊNIO DO TITULAR, e este contrato não "
                "tem um. Preencha \"Convênio do titular\" no contrato — ou "
                "crie o contrato pelo botão \"Criar contrato\" na lista de "
                "convênios da ficha do paciente, que já o preenche.")
        return super()._gz_dica_ausentes(faltam)

    # ── anexos gerados ───────────────────────────────────────────────
    def _gz_pessoas_do_anexo(self):
        v = self.vinculo_id
        if self.dependente_vinculo_ids:
            return self.dependente_vinculo_ids
        # A família pela primitiva única (T5, 12/10/2026): os ativos nesta UC.
        if not v:
            return self.env["gz.clinica.paciente.convenio"]
        return self.env["gz.clinica.paciente.convenio"].sudo()._gz_vinculos_familia(
            v.paciente_id, v.convenio_id)

    def _gz_anexo_grupo_familiar(self):
        v = self.vinculo_id
        if not v:
            raise UserError(_("O anexo de grupo familiar exige o convênio do "
                              "titular no contrato."))
        blocos = [self._gz_ficha(_("TITULAR"), [
            (_("Nome completo"), v.paciente_id.name),
            (_("CPF"), _documento_br(v.paciente_id.vat)),
            (_("Data de nascimento"), _data(v.paciente_id.data_nascimento)),
            (_("Unidade Consumidora"), v.uc_id.numero or
             v.numero_identificacao)])]
        for n, d in enumerate(self._gz_pessoas_do_anexo(), 1):
            mae, pai = self._gz_filiacao_do_anexo(d.paciente_id)
            blocos.append(self._gz_ficha(_("DEPENDENTE %s") % n, [
                (_("Nome completo"), d.paciente_id.name),
                (_("CPF"), _documento_br(d.paciente_id.vat)),
                (_("Data de nascimento"),
                 _data(d.paciente_id.data_nascimento)),
                (_("Nome da mãe"), mae),
                (_("Nome do pai"), pai),
                (_("Data de inclusão"), _data(d.data_adesao))]))
        return Markup("").join(blocos)

    def _gz_filiacao_do_anexo(self, paciente):
        """Nome da mãe e do pai do dependente, como saem no Anexo I (19/10/2026, entrega 1910b):
        os do cadastro (`gz_clinica`, campos do paciente); vazio — o dependente que entrou antes
        da mudança — sai "Não informado". O termo JÁ assinado não muda: o PDF guardado é o que
        foi assinado. Leitura em `sudo`: os dois campos são só de usuário interno (LGPD), e o
        termo também nasce pelo autoatendimento, que roda como o usuário público."""
        pessoa = paciente.sudo()
        vazio = _("Não informado")
        return pessoa.gz_nome_mae or vazio, pessoa.gz_nome_pai or vazio

    def _gz_anexo_condicoes_plano(self):
        p = self._gz_dados().get("plano")
        if not p:
            raise UserError(_("O anexo de condições exige o convênio do "
                              "titular no contrato."))
        blocos = [self._gz_ficha(_("CONDIÇÕES DO PLANO"), [
            (_("Plano"), p["nome"]),
            (_("Mensalidade do titular"), "R$ %s" % p["mensalidade_titular"]),
            (_("Mensalidade por dependente"),
             "R$ %s" % p["mensalidade_dependente"]),
            (_("Taxa de adesão"), _taxa(self.vinculo_id.plano_id.taxa_adesao)),
            (_("Taxa por inclusão"),
             _taxa(self.vinculo_id.plano_id.taxa_inclusao_dependente)),
            (_("Limite de dependentes"), p["limite_dependentes"]),
            (_("Permanência mínima (meses)"), p["permanencia_meses"]),
            (_("Multa por saída antecipada"), p["multa_descricao"]),
            (_("Trocas permitidas"), p["trocas_max"]),
            (_("Período das trocas (meses)"), p["trocas_periodo_meses"]),
            (_("Retorno de quem saiu (dias)"), p["quarentena_dias"]),
            (_("Procedimentos incluídos por pessoa/mês"),
             p["teto_incluidos_mes"])])]
        for prazo in self.vinculo_id.plano_id.prazo_ids:
            blocos.append(self._gz_ficha(_("PRAZO PARA USO DO DESCONTO"), [
                (_("Procedimento ou grupo"), prazo.descricao or
                 _("Procedimentos")),
                (_("Prazo (dias da inclusão)"), prazo.dias),
                (_("Antes do prazo"), _("Preço particular"))]))
        return Markup("").join(blocos)

    # ── termo assinado: só registra ──────────────────────────────────
    def _gz_registrar_no_convenio(self, texto):
        vinculos = (self.vinculo_id | self.dependente_vinculo_ids).sudo()
        for vinculo in vinculos:
            vinculo.paciente_id.message_post(
                body=texto, subtype_xmlid="mail.mt_note")

    def _gz_efeito_adesao(self):
        v = self.vinculo_id.sudo()
        if not v or v.aceite_estado == "aceito":
            return
        if self.sudo().assinatura_meio == "papel":
            # FR9: o termo impresso e assinado à mão — o aceite "presencial" que já existia (o
            # assistente "Registrar aceite"), com o papel anexado como prova.
            termo = self.sudo()
            quando = fields.Datetime.context_timestamp(
                termo.with_context(tz=termo.company_id.partner_id.tz or "America/Sao_Paulo"),
                termo.papel_em or fields.Datetime.now()).strftime("%d/%m/%Y")
            v.gz_registrar_aceite(
                "presencial", _("Termo %(n)s impresso e assinado à mão, anexado por %(u)s em "
                                "%(d)s") % {"n": self.name, "u": termo.papel_por_id.name or "-",
                                            "d": quando},
                documento=termo.papel_documento, nome_documento=termo.papel_nome)
            return
        pedido = self.request_id
        v.gz_registrar_aceite(
            "assinatura", _("Termo %s assinado eletronicamente") % self.name,
            documento=pedido.documento_assinado,
            nome_documento=pedido.documento_assinado_nome)

    def _gz_em_papel(self):
        """FR9: " (em papel)" no registro do termo assinado à mão."""
        return _(" (em papel)") if self.sudo().assinatura_meio == "papel" else ""

    def _gz_efeito_inclusao(self):
        # E3 (obra ARQ F3): o termo de inclusão assinado passa pelo motor de família (`incluir`,
        # `motor_termo.py`). BUG-06/C12 mora lá: o titular ganhou falecimento (informado ou
        # confirmado) depois de o termo nascer? O motor recusa, o efeito fica "falhou" com a frase
        # ("Transferir titularidade") e a atividade vai ao responsável
        # (`gz_contratos._gz_aplicar_efeito`). Reexecutável depois do "Não é falecimento".
        self._gz_motor_efeito_do_termo()
        self._gz_registrar_no_convenio(
            _("Termo de inclusão %s assinado pelo titular%s.") % (self.name, self._gz_em_papel()))

    def _gz_efeito_exclusao(self):
        # E3 (obra ARQ F3): a saída que o termo pede (o titular tira, o próprio dependente sai ou
        # vira titular) é feita pelo motor de família (`motor_termo.py`); o termo de exclusão
        # automático (gerado DEPOIS da saída) só registra.
        self._gz_motor_efeito_do_termo()
        # Obra 0512 (Q49): com a saída assinada pelo PRÓPRIO dependente adulto (o balcão, "Sair do
        # convênio (assinado por ele)"), o registro diz quem assinou de fato — o contratante do
        # termo (`_gz_termo_assinante`), e não "o titular".
        contrato = self.sudo()
        assinante = contrato.parte_ids.filtered(lambda p: p.papel == "contratante")[:1].partner_id
        titular = contrato.vinculo_id.paciente_id
        if assinante and titular and assinante != titular:
            texto = _("Termo de exclusão %(t)s assinado pelo próprio dependente, %(d)s%(p)s.") % {
                "t": self.name, "d": assinante.name, "p": self._gz_em_papel()}
        else:
            texto = _("Termo de exclusão %s assinado pelo titular%s.") % (
                self.name, self._gz_em_papel())
        self._gz_registrar_no_convenio(texto)

    def _gz_efeito_cancelamento(self):
        self._gz_registrar_no_convenio(
            _("Termo de cancelamento %s assinado pelo titular%s.") % (
                self.name, self._gz_em_papel()))

    @api.onchange("vinculo_id")
    def _onchange_vinculo_id(self):
        """Contratante = o titular do convênio escolhido."""
        titular = self.vinculo_id.paciente_id
        if titular and not self.parte_ids.filtered(
                lambda p: p.papel == "contratante"):
            self.parte_ids = [(0, 0, {
                "papel": "contratante", "partner_id": titular.id,
                "nome": titular.name, "documento": titular.vat or False,
                "email": titular.email, "telefone": titular.phone})]
