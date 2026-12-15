# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Admissão brasileira no cadastro de funcionário.

CPF, título de eleitor, data de admissão e a exigência de documentos por
vínculo. Tudo sobre hr.employee nativo — profissional de saúde,
atendente CLT e supervisor PJ são o MESMO cadastro com marcadores
diferentes, como paciente é um contato com marcador.

Por que CLT/PJ não virou campo novo
-----------------------------------
O Odoo 19 já tem contract_type_id (hr.contract.type), cujo rótulo em
português é "Tipo do contrato" e cuja tabela vem com registros europeus
(Permanent, Temporary, Interim, Seasonal) que arquivamos. Criamos CLT e
PJ como dados.

Não usamos o structure_type_id ("Pay Category"), que era o candidato
óbvio pela tela: ele existe para dizer ao motor de folha QUAL ESTRUTURA
DE CÁLCULO aplicar. Ocupá-lo com CLT/PJ funcionaria hoje e cobraria caro
no dia em que entrasse um módulo de folha brasileiro — que procuraria
ali a estrutura e encontraria natureza de vínculo.
"""
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


# Teto por rodada dos crons deste arquivo.
#
# `search` sem `limit` num cron carrega a tabela inteira em memória. Numa
# base com anos de histórico isso estoura de madrugada, quando ninguém
# está olhando — e o sintoma é o cron parar de rodar, não um erro que
# alguém veja.
#
# Melhor processar N por dia SEMPRE que processar tudo uma vez e travar.
# O que sobra entra na rodada seguinte, porque o domínio continua
# casando com ele.
GZ_TETO_CRON = 500

_logger = logging.getLogger(__name__)

XMLID_CLT = "gz_addons.contract_type_clt"
XMLID_PJ = "gz_addons.contract_type_pj"


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # ------------------------------------------------------------------
    # Documentos brasileiros
    # ------------------------------------------------------------------
    gz_cpf = fields.Char(
        string="CPF",
        groups="hr.group_hr_user",
        tracking=True,
        help="Obrigatório para ativar o funcionário. O cadastro pode ser "
             "salvo sem, para o RH abrir a ficha antes de ter o documento "
             "em mãos.",
    )
    gz_titulo_eleitor = fields.Char(
        string="Título de Eleitor",
        groups="hr.group_hr_user",
        help="Opcional.",
    )

    # ------------------------------------------------------------------
    # Vínculo
    # ------------------------------------------------------------------
    gz_vinculo = fields.Selection(
        [("clt", "CLT"), ("pj", "PJ"), ("outro", "Outro")],
        string="Vínculo",
        compute="_compute_gz_vinculo",
        store=True,
        groups="hr.group_hr_user",
        help="Derivado do Tipo do contrato. Existe para filtrar e agrupar "
             "sem depender do nome do registro, que alguém pode renomear.",
    )

    @api.depends("contract_type_id")
    def _compute_gz_vinculo(self):
        clt = self.env.ref(XMLID_CLT, raise_if_not_found=False)
        pj = self.env.ref(XMLID_PJ, raise_if_not_found=False)
        for emp in self:
            tipo = emp.contract_type_id
            if clt and tipo == clt:
                emp.gz_vinculo = "clt"
            elif pj and tipo == pj:
                emp.gz_vinculo = "pj"
            else:
                emp.gz_vinculo = "outro" if tipo else False

    # ------------------------------------------------------------------
    # A PJ do prestador
    # ------------------------------------------------------------------
    gz_pj_partner_id = fields.Many2one(
        "res.partner", string="Empresa (PJ) do prestador",
        domain="[('is_company', '=', True)]",
        groups="hr.group_hr_user", tracking=True,
        help="A empresa que emite a nota contra a clínica.\n\n"
             "Separada do 'Contato de trabalho' de propósito: aquele é "
             "a PESSOA — CRM, telefone, agenda, dados clínicos. Este é "
             "quem recebe.\n\n"
             "Sem ele, no fechamento do mês alguém precisa descobrir "
             "à mão para quem emitir cada pagamento.")

    @api.constrains("gz_vinculo", "gz_pj_partner_id")
    def _check_pj_partner(self):
        """PJ sem empresa é pendência, não erro.

        **Não levanta exceção**, e a escolha é deliberada: exigir a PJ
        no cadastro travaria a admissão de quem ainda está abrindo a
        empresa — situação comum, e o RH não pode ficar esperando.

        O aviso aparece no formulário (`gz_pj_pendente`), e a validação
        dura acontece onde importa: na hora de apurar a comissão.
        """
        return True

    gz_pj_pendente = fields.Boolean(
        compute="_compute_gz_pj_pendente",
        help="PJ marcada como vínculo e sem empresa informada.")

    @api.model_create_multi
    def create(self, vals_list):
        """Marca a PJ como representante ao vinculá-la.

        Sem isto, alguém preencheria a PJ no funcionário, acharia que
        acabou, e a comissão não apuraria — porque a OCA só reconhece
        quem tem `agent=True`.

        Dois cadastros para uma decisão só é onde o operador erra.
        """
        empregados = super().create(vals_list)
        empregados._gz_sincronizar_agente()
        return empregados

    def write(self, vals):
        resultado = super().write(vals)
        if "gz_pj_partner_id" in vals or "gz_vinculo" in vals:
            self._gz_sincronizar_agente()
        return resultado

    def _gz_sincronizar_agente(self):
        """A PJ de um profissional PJ vira representante.

        **Não desmarca no sentido inverso.** Tirar o vínculo aqui não
        pode apagar o `agent=True` da PJ: ela pode ter comissões
        históricas, e desmarcar esconderia as liquidações passadas.
        """
        for emp in self:
            pj = emp.gz_pj_partner_id
            if not pj or emp.gz_vinculo != "pj":
                continue
            if not pj.sudo().agent:
                pj.sudo().agent = True
                _logger.info(
                    "GZ RH: %s marcada como representante por vínculo "
                    "com %s.", pj.display_name, emp.display_name)

    @api.depends("gz_vinculo", "gz_pj_partner_id")
    def _compute_gz_pj_pendente(self):
        for emp in self:
            emp.gz_pj_pendente = (
                emp.gz_vinculo == "pj" and not emp.gz_pj_partner_id)

    # ------------------------------------------------------------------
    # Data de admissão
    # ------------------------------------------------------------------
    gz_data_admissao = fields.Date(
        string="Data de Admissão",
        compute="_compute_gz_data_admissao",
        store=True,
        readonly=False,
        groups="hr.group_hr_user",
        tracking=True,
        help="Preenchida a partir do início do primeiro contrato. Pode "
             "ser digitada quando ainda não há contrato registrado — e o "
             "valor digitado prevalece.",
    )

    @api.depends("version_ids.contract_date_start")
    def _compute_gz_data_admissao(self):
        """Computado com readonly=False e store=True.

        O padrão do próprio Odoo (é assim que o structure_type_id se
        comporta): enquanto ninguém tocou no campo, ele acompanha o
        contrato; digitado à mão, o valor do usuário prevalece.

        Escolhido em vez de campo puramente digitado porque data de
        admissão É o início do primeiro contrato — não é outra
        informação. Campo digitado que duplica dado derivável diverge na
        primeira correção feita de um lado só. E escolhido em vez de
        computado puro porque o RH abre a ficha antes de existir
        contrato, e aí o campo nasceria vazio sem como preencher.
        """
        for emp in self:
            primeira = emp._get_first_contract_date()
            if primeira:
                emp.gz_data_admissao = primeira
            elif not emp.gz_data_admissao:
                emp.gz_data_admissao = False

    # ------------------------------------------------------------------
    # Documentação pendente
    # ------------------------------------------------------------------
    gz_documento_count = fields.Integer(
        compute="_compute_gz_documentos_rh", groups="hr.group_hr_user")
    gz_documento_vencido_count = fields.Integer(
        compute="_compute_gz_documentos_rh", groups="hr.group_hr_user")
    gz_documentos_faltando = fields.Char(
        string="Documentos pendentes",
        compute="_compute_gz_documentos_rh",
        search="_search_gz_documentos_faltando",
        groups="hr.group_hr_user",
    )

    def _search_gz_documentos_faltando(self, operador, valor):
        """Torna o campo filtrável apesar de não armazenado.

        Sem isto, o filtro "Com documentação pendente" na busca do RH
        levantaria erro ao ser clicado — computado sem store e sem
        search não é pesquisável, e a falha só apareceria em uso.

        Não armazenamos porque a pendência depende do catálogo de tipos:
        marcar um documento novo como obrigatório mudaria a resposta de
        TODOS os funcionários, e um campo armazenado ficaria desatualizado
        até alguém recomputar. Calcular na hora é mais barato que manter
        coerente.
        """
        if operador not in ("=", "!=") or valor is not False:
            return []
        pendentes = [emp.id for emp in self.sudo().search([])
                     if emp.gz_documentos_faltando]
        # ('!=', False) → tem pendência; ('=', False) → está em dia.
        tem_pendencia = operador == "!="
        return [("id", "in" if tem_pendencia else "not in", pendentes)]

    def _gz_tipos_exigidos(self):
        """Tipos de documento que ESTE funcionário precisa entregar.

        A lista é dado, não código: sai do catálogo gz.tipo.documento
        filtrado por vínculo. Mudar o que a admissão exige é editar
        registros, não fazer deploy.
        """
        self.ensure_one()
        Tipos = self.env["gz.tipo.documento"].sudo()
        dominio = [("aplica_a_funcionario", "=", True),
                   ("obrigatorio", "=", True)]
        if self.gz_vinculo == "clt":
            dominio.append(("aplica_a_clt", "=", True))
        elif self.gz_vinculo == "pj":
            dominio.append(("aplica_a_pj", "=", True))

        tipos = Tipos.search(dominio)
        # Reservista: cobrança condicional ao gênero, e SÓ quando ele
        # está informado. Gênero é dado sensível; ausente, não vira
        # pendência — a alternativa seria cobrar de todo mundo ou
        # forçar o preenchimento, e as duas são piores.
        return tipos.filtered(
            # 'sex', não 'gender': o campo do Odoo 19 se chama sex e é
            # rotulado "Gender" na tela. Confirmado no fonte do hr — o
            # nome intuitivo teria quebrado o depends em silêncio.
            lambda t: not t.exige_sexo_masculino or self.sex == "male")

    @api.depends("gz_vinculo", "sex")
    def _compute_gz_documentos_rh(self):
        Anexo = self.env["ir.attachment"].sudo()
        por_func = {}
        if self.ids:
            for anexo in Anexo.search([
                ("res_model", "=", "hr.employee"),
                ("res_id", "in", self.ids),
                ("gz_documento_rh", "=", True),
            ]):
                por_func.setdefault(anexo.res_id, []).append(anexo)

        for emp in self:
            anexos = por_func.get(emp.id, [])
            emp.gz_documento_count = len(anexos)
            emp.gz_documento_vencido_count = sum(
                1 for a in anexos if a.gz_status_validade == "vencido")

            enviados = {a.gz_tipo_documento_id.id for a in anexos
                        if a.gz_tipo_documento_id}
            faltando = [t.name for t in emp._gz_tipos_exigidos()
                        if t.id not in enviados]
            emp.gz_documentos_faltando = ", ".join(faltando) or False

    def action_gz_documentos_rh(self):
        """Abre os documentos do funcionário, prontos para anexar.

        O contexto já traz o funcionário e o marcador de RH — sem isso,
        o arquivo subiria como anexo comum e sumiria da própria lista
        onde foi criado.

        E traz também o PRIMEIRO TIPO PENDENTE como padrão. Sem esse
        detalhe, quem chega aqui pelo alerta "Documentação pendente"
        ainda precisa descobrir sozinho qual tipo escolher no formulário
        — e tipo em branco é justamente o que faz o documento não contar
        como entregue. O alerta cobrava e a tela devolvia o trabalho.
        """
        self.ensure_one()
        contexto = {
            "default_res_model": "hr.employee",
            "default_res_id": self.id,
            "default_gz_documento_rh": True,
        }
        enviados = {
            a.gz_tipo_documento_id.id
            for a in self.env["ir.attachment"].sudo().search([
                ("res_model", "=", "hr.employee"),
                ("res_id", "=", self.id),
                ("gz_documento_rh", "=", True),
            ]) if a.gz_tipo_documento_id
        }
        pendentes = [t for t in self._gz_tipos_exigidos()
                     if t.id not in enviados]
        if pendentes:
            contexto["default_gz_tipo_documento_id"] = pendentes[0].id

        return {
            "type": "ir.actions.act_window",
            "name": _("Documentos de %s") % self.name,
            "res_model": "ir.attachment",
            "view_mode": "list,form",
            "domain": [("res_model", "=", "hr.employee"),
                       ("res_id", "=", self.id),
                       ("gz_documento_rh", "=", True)],
            "context": contexto,
            "help": _(
                "<p class='o_view_nocontent_smiling_face'>Nenhum documento "
                "anexado</p><p>Use <b>Novo</b> para anexar. Escolha o tipo "
                "— é ele que define a validade e faz o documento contar "
                "como entregue.</p><p class='text-muted'>Arquivos soltos "
                "no chatter não entram aqui: sem tipo, não há controle de "
                "vencimento.</p>"),
        }

    # ------------------------------------------------------------------
    # CPF: valida sempre, exige para ativar
    # ------------------------------------------------------------------
    @api.constrains("gz_cpf")
    def _check_gz_cpf(self):
        """Formato inválido bloqueia; ausência não.

        Duas regras diferentes de propósito. CPF ERRADO é erro de
        digitação e não deve entrar na base em hipótese alguma. CPF
        AUSENTE é estado normal de uma admissão em andamento — travar
        aqui obrigaria o RH a esperar o documento para abrir a ficha.
        """
        for emp in self:
            if not emp.gz_cpf:
                continue
            digitos = re.sub(r"\D", "", emp.gz_cpf)
            if not self.env["res.partner"]._gz_is_valid_cpf(digitos):
                raise ValidationError(_(
                    "O CPF informado para '%s' não é válido. Confira a "
                    "digitação."
                ) % (emp.name or ""))

    def action_gz_ativar(self):
        """Reativa o funcionário, exigindo CPF.

        Por que NÃO é @api.constrains("active", "gz_cpf")
        -------------------------------------------------
        Era, e estava errado. active=True é o PADRÃO do hr.employee:
        toda criação nascia ativa, a constraint disparava, e cadastrar
        funcionário sem CPF virou impossível — exatamente o oposto do
        combinado, que era "a ficha nasce antes do documento chegar".

        O sintoma foi cirúrgico: quatro testes do gz_clinica, que só
        criavam um profissional para exercitar triagem e máquina de
        estados, passaram a falhar com "Informe o CPF". Uma regra do RH
        vazou para o módulo clínico — e vazaria igual para qualquer
        importação, integração ou cadastro rápido.

        Regra de negócio precisa de gatilho explícito, não de constraint
        sobre campo com default. Este método é o botão "Ativar"; o
        arquivamento e a criação seguem livres.
        """
        for emp in self:
            if not emp.gz_cpf:
                raise UserError(_(
                    "Informe o CPF de '%s' antes de ativá-lo.\n\n"
                    "Enquanto o documento não chega, o cadastro pode "
                    "existir arquivado."
                ) % (emp.name or ""))

            # Documentos também: é a efetivação, não a admissão.
            #
            # A regra combinada: a pessoa é contratada, o cadastro nasce
            # e ela vai enviando os documentos. Ao começar a trabalhar de
            # fato, tem de estar tudo entregue.
            #
            # O CPF já era verificado aqui; os documentos não eram
            # verificados em momento nenhum — o alerta de pendências
            # avisava e nada impedia a ativação. Quem ignorasse o aviso
            # ativava o funcionário com documentação incompleta, e depois
            # ninguém revisitava.
            #
            # Ativar é o gatilho certo, e não o cadastro: bloquear na
            # criação obrigaria o RH a guardar a ficha numa gaveta até o
            # último papel chegar — e aí o sistema não sabe que falta
            # algo, perdendo justamente o acompanhamento.
            faltando = emp.gz_documentos_faltando
            if faltando:
                raise UserError(_(
                    "Faltam documentos de '%(nome)s' para ativá-lo:\n\n"
                    "%(faltando)s\n\n"
                    "O cadastro pode seguir arquivado enquanto a "
                    "documentação chega — é para isso que ele existe "
                    "antes da efetivação.",
                    nome=emp.name or "", faltando=faltando))
        return self.write({"active": True})

    # ------------------------------------------------------------------
    # Aviso de vencimento
    # ------------------------------------------------------------------
    @api.model
    def _cron_gz_avisar_documentos_rh(self):
        """Atividade para o RH quando documento vence ou está a vencer.

        Atividade e não mensagem: aparece em "Minhas Atividades", tem
        prazo e some quando resolvida. Mensagem no chatter vira ruído e
        ninguém age.

        Guarda de duplicidade obrigatória — o cron roda diariamente e um
        exame admissional vencido geraria uma atividade por dia até
        alguém reparar. Mesmo padrão do aviso de reajuste de contratos.

        O status de validade é recalculado pelo cron do gz_addons, que
        já roda; aqui só lemos o resultado.
        """
        Anexo = self.env["ir.attachment"].sudo()
        pendentes = Anexo.search([
            ("res_model", "=", "hr.employee"),
            ("gz_documento_rh", "=", True),
            ("gz_status_validade", "in", ("vencido", "a_vencer")),
        ], limit=GZ_TETO_CRON)
        if not pendentes:
            return True

        modelo_id = self.env["ir.model"]._get_id("hr.employee")
        tipo = self.env.ref("mail.mail_activity_data_todo")
        Atividade = self.env["mail.activity"].sudo()
        criadas = 0

        por_func = {}
        for anexo in pendentes:
            por_func.setdefault(anexo.res_id, []).append(anexo)

        falhas = 0
        # savepoint por funcionário: criar atividade pode falhar por
        # responsável sem usuário ativo, por exemplo. Sem isolamento, um
        # funcionário derruba o aviso de todos os outros — e documento
        # vencido sem aviso é justamente o que o cron existe para evitar.
        for emp_id, anexos in por_func.items():
            try:
                with self.env.cr.savepoint():
                    emp = self.browse(emp_id).exists()
                    if not emp:
                        continue
                    ja_tem = Atividade.search_count([
                        ("res_model_id", "=", modelo_id),
                        ("res_id", "=", emp_id),
                        ("activity_type_id", "=", tipo.id),
                    ])
                    if ja_tem:
                        continue

                    responsavel = emp.parent_id.user_id or self.env.ref(
                        "base.user_admin", raise_if_not_found=False) or self.env.user
                    itens = "; ".join(
                        "%s (%s)" % (a.name, dict(
                            a._fields["gz_status_validade"].selection).get(
                                a.gz_status_validade, a.gz_status_validade))
                        for a in anexos[:10])
                    Atividade.create({
                        "res_model_id": modelo_id,
                        "res_id": emp_id,
                        "activity_type_id": tipo.id,
                        "user_id": responsavel.id,
                        "summary": _("Documentos a renovar: %s") % (emp.name or ""),
                        "note": _("<p>Documentos vencidos ou próximos do "
                                  "vencimento:</p><p>%s</p>") % itens,
                        "date_deadline": fields.Date.context_today(self),
                    })
                criadas += 1
            except Exception as exc:  # noqa: BLE001
                falhas += 1
                _logger.warning(
                    "GZ RH: falha ao avisar sobre documentos do "
                    "funcionário %s: %s", emp_id, exc)

        _logger.info(
            "GZ RH: %s funcionário(s) com documento a renovar, %s "
            "atividade(s) criada(s).", len(por_func), criadas)
        return True
