# -*- coding: utf-8 -*-
"""
Extensão de res.partner — dados clínicos de paciente.

SSOT: nome, telefone, e-mail, foto, CPF (l10n_br_base) moram em
res.partner. Aqui só adicionamos campos clínicos específicos.
"""
import logging
import re

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError, RedirectWarning

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_paciente = fields.Boolean("É Paciente", default=False, help="Marca o contato como paciente: libera a ficha clínica, agenda e convênio. Contatos comerciais ficam desmarcados.")

    def init(self):
        """Índice funcional sobre os dígitos do CPF — acelera tanto a
        constraint de unicidade quanto a busca do totem de auto check-in,
        que usam a mesma expressão regexp_replace."""
        super().init()
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS res_partner_gz_cpf_digits_idx
            ON res_partner (regexp_replace(vat, '\\D', '', 'g'))
            WHERE is_paciente = TRUE AND vat IS NOT NULL
        """)

    @api.constrains("vat", "is_paciente")
    def _check_cpf_unico_paciente(self):
        """Impede dois PACIENTES com o mesmo CPF — em saúde, cadastro
        duplicado significa risco de prontuário trocado e de check-in
        na pessoa errada no totem.

        Comparação feita no SQL (uma query, usa o índice funcional) em
        vez de varrer todos os partners em Python — com 20.000+ pacientes
        a diferença é entre milissegundos e segundos por save."""
        for rec in self:
            if not rec.is_paciente or not rec.vat or rec.is_company:
                continue
            digitos = re.sub(r"\D", "", rec.vat)
            if len(digitos) != 11:
                continue  # validação de formato é papel do l10n_br
            self.env.cr.execute(
                """
                SELECT id, name, active FROM res_partner
                 WHERE id != %s
                   AND is_paciente = TRUE
                   AND COALESCE(is_company, FALSE) = FALSE
                   AND vat IS NOT NULL
                   AND regexp_replace(vat, '\\D', '', 'g') = %s
                 LIMIT 1
                """,
                (rec.id, digitos),
            )
            linha = self.env.cr.fetchone()
            if linha and not linha[2]:
                # Arquivado (saiu do convênio): some das buscas, e a
                # recepção não acharia o "cadastro existente". O botão leva
                # direto a ele — desarquivar preserva o histórico clínico.
                existente = self.browse(linha[0]).with_context(
                    active_test=False)
                raise RedirectWarning(_(
                    "Já existe um paciente com este CPF: %s. O cadastro está "
                    "ARQUIVADO (a pessoa saiu do convênio).\n\nAbra o "
                    "cadastro e use \"Desarquivar\": o histórico clínico "
                    "continua nele.", linha[1]),
                    existente._get_records_action(), _("Abrir o cadastro"))
            if linha:
                raise ValidationError(_(
                    "Já existe um paciente cadastrado com este CPF: %s.\n\n"
                    "Verifique se não é um cadastro duplicado — se a "
                    "pessoa é a mesma, use o cadastro existente.",
                    linha[1],
                ))

    # ── Ocultação de abas comerciais movida para o gz_addons (19.0.7.0.0)
    #
    # Havia aqui um _get_view que escondia abas do formulário de contato
    # quando is_paciente and not is_company. Saiu por dois motivos:
    #
    # 1. Estava quebrado. A lista continha "partner_assign" e
    #    "geo_localization"; nenhum dos dois existe. O nome real é
    #    "geo_location", do base_geolocalize. Como xpath sem
    #    correspondência devolve lista vazia, o laço não iterava e a aba
    #    "Atribuição de parceiro" continuava visível — sem erro nem log.
    #
    # 2. Estava no módulo errado. A regra vale para todo indivíduo, seja
    #    paciente ou não: é higiene de cadastro de contato, não regra
    #    clínica. Mesmo raciocínio que tirou os documentos daqui.
    #
    # Agora em gz_addons/models/res_partner_form.py, com log que denuncia
    # nome de página inexistente em vez de ignorá-lo.

    # ── Alerta de anexos removido (v2.1.3): a gestão de documentos
    # do contato passou a ser feita pelo módulo gz_addons (menu
    # "Documentos", com tipos, validade e base centralizada). O campo
    # tem_anexos_cadastro e seu compute (que rodava um search_count em
    # ir.attachment a cada carregamento do formulário) foram removidos
    # junto com o alerta que dependia deles.

    # ── Dados Clínicos ──
    data_nascimento = fields.Date("Data de Nascimento", tracking=True, help="Base da idade, da preferência por idade e da regra do titular adulto (18 anos). Não é editável pelo portal.")
    idade = fields.Char("Idade", compute="_compute_idade", help="Calculada pela data de nascimento.")
    idade_num = fields.Integer(
        "Idade (anos)", compute="_compute_idade",
        help="Idade numérica em anos completos — permite ordenar e "
             "filtrar por idade em relatórios (o campo 'Idade' textual "
             "não permite).",
    )
    sexo = fields.Selection(
        [("M", "Masculino"), ("F", "Feminino"), ("O", "Outro")], string="Sexo", help="Sexo, para contexto clínico e relatórios.")
    tipo_sanguineo = fields.Selection(
        [
            ("A+", "A+"), ("A-", "A-"),
            ("B+", "B+"), ("B-", "B-"),
            ("AB+", "AB+"), ("AB-", "AB-"),
            ("O+", "O+"), ("O-", "O-"),
        ],
        string="Tipo Sanguíneo", help="Informação de segurança exibida na ficha clínica.")
    alergias = fields.Text("Alergias", help="Aparece em destaque na consulta e é cruzada com a prescrição. Registre o que o paciente relata, mesmo sem confirmação.")
    medicacoes_uso_regular = fields.Text("Medicações de Uso Regular", help="Medicamentos de uso contínuo. Aparece para o profissional durante o atendimento.")
    informacoes_criticas = fields.Text(
        "Informações Críticas",
        help="Informações que todo profissional deve ver antes do atendimento.",
    )
    falecido = fields.Boolean("Falecido", help="Indica óbito: a idade para de contar na data do falecimento e o nome ganha (falecido). O prontuário é preservado.")
    data_falecimento = fields.Date("Data de Falecimento", help="Data do óbito, quando conhecida.")

    # ── Relacionamentos ──
    convenio_ids = fields.One2many(
        "gz.clinica.paciente.convenio", "paciente_id", string="Convênios", help="Vínculos com convênios: titular ou dependente, número (UC ou carteirinha) e situação.")
    tem_convenio_ativo = fields.Boolean(
        "Convênio Ativo", compute="_compute_tem_convenio_ativo", store=True, help="Há pelo menos um vínculo de convênio ativo.")
    convenio_principal_display = fields.Char(
        "Convênio",
        compute="_compute_convenio_principal_display",
        help="Primeiro convênio ativo do paciente, exibido na lista.",
    )

    @api.depends("convenio_ids", "convenio_ids.ativo", "convenio_ids.convenio_id")
    def _compute_convenio_principal_display(self):
        for rec in self:
            ativos = rec.convenio_ids.filtered(lambda c: c.ativo)
            if ativos:
                nomes = ", ".join(ativos.mapped("convenio_id.name"))
                rec.convenio_principal_display = nomes
            else:
                rec.convenio_principal_display = ""
    # LGPD (26/09/2026): histórico clínico só para quem atende; a pesquisa
    # socioeconômica, para a equipe da clínica. Antes, QUALQUER usuário
    # lia esses dados (havia leitura global nos modelos).
    doenca_ids = fields.One2many(
        "gz.clinica.paciente.doenca", "paciente_id", string="Doenças", help="Condições de saúde com CID-10 e status (ativa, controlada, crônica).",
        groups="gz_clinica.group_medico,gz_clinica.group_dentista,gz_clinica.group_enfermagem,gz_clinica.group_gestor,base.group_system")
    vacina_ids = fields.One2many(
        "gz.clinica.paciente.vacina", "paciente_id", string="Vacinas", help="Histórico de vacinação com lote e próxima dose.",
        groups="gz_clinica.group_medico,gz_clinica.group_dentista,gz_clinica.group_enfermagem,gz_clinica.group_gestor,base.group_system")
    estilo_vida_ids = fields.One2many(
        "gz.clinica.estilo.vida", "paciente_id", string="Estilo de Vida", help="Hábitos (tabagismo, álcool, sono, exercício) — contexto para o profissional.",
        groups="gz_clinica.group_medico,gz_clinica.group_dentista,gz_clinica.group_enfermagem,gz_clinica.group_gestor,base.group_system")
    socioeconomico_ids = fields.One2many(
        "gz.clinica.socioeconomico", "paciente_id", string="Pesquisa", help="Pesquisa socioeconômica. Dado sensível: preencha só com consentimento do paciente.",
        groups="gz_clinica.group_medico,gz_clinica.group_dentista,gz_clinica.group_enfermagem,gz_clinica.group_gestor,base.group_system,gz_clinica.group_recepcao")
    consulta_ids = fields.One2many(
        "gz.clinica.consulta", "paciente_id", string="Consultas", help="Todas as consultas do paciente, em qualquer situação.")
    prescricao_ids = fields.One2many(
        "gz.clinica.prescricao", "paciente_id", string="Prescrições", help="Prescrições emitidas para o paciente.")
    exame_ids = fields.One2many(
        "gz.clinica.exame", "paciente_id", string="Exames", help="Exames solicitados para o paciente.")

    # ── Smart buttons ──
    # Rótulos no plural "nº de X" para não colidirem com os One2many
    # acima, que já usam "Consultas", "Prescrições" e "Exames". Dois
    # campos com o mesmo label no mesmo modelo confundem na exportação e
    # no seletor de campos de relatório — o operador não sabe qual dos
    # dois está escolhendo.
    consulta_count = fields.Integer(
        compute="_compute_paciente_counts", string="Nº de consultas", help="Quantidade de consultas do paciente.")
    gz_agendamento_count = fields.Integer(
        compute="_compute_gz_agendamento_count", string="Agendamentos",
        help="Atendimentos AGENDADOS de hoje em diante — os que ainda "
             "podem ser remarcados ou cancelados.")
    prescricao_count = fields.Integer(
        compute="_compute_paciente_counts", string="Nº de prescrições", help="Quantidade de prescrições do paciente.")
    exame_count = fields.Integer(
        compute="_compute_paciente_counts", string="Nº de exames", help="Quantidade de exames do paciente.")

    # ── Computes ──

    @api.depends("data_nascimento", "falecido", "data_falecimento")
    def _compute_idade(self):
        for rec in self:
            if not rec.data_nascimento:
                rec.idade = ""
                rec.idade_num = 0
                continue
            fim = (
                rec.data_falecimento
                if rec.falecido and rec.data_falecimento
                else fields.Date.today()
            )
            delta = relativedelta(fim, rec.data_nascimento)
            partes = []
            if delta.years:
                partes.append(f"{delta.years}a")
            if delta.months:
                partes.append(f"{delta.months}m")
            if not partes:
                partes.append(f"{delta.days}d")
            sufixo = " (falecido)" if rec.falecido else ""
            rec.idade = " ".join(partes) + sufixo
            rec.idade_num = delta.years

    @api.depends("convenio_ids.ativo")
    def _compute_tem_convenio_ativo(self):
        for rec in self:
            rec.tem_convenio_ativo = bool(
                rec.convenio_ids.filtered(lambda c: c.ativo)
            )

    def _compute_paciente_counts(self):
        for rec in self:
            rec.consulta_count = len(rec.consulta_ids)
            rec.prescricao_count = len(rec.prescricao_ids)
            rec.exame_count = len(rec.exame_ids)

    # Botões COMERCIAIS que não servem para paciente (26/09/2026):
    # Oportunidades (CRM), Vendas e Funcionário (RH). Vêm de módulos dos
    # quais este não depende, e o de Vendas é declarado por ação (sem nome
    # fixo) — então são achados pelo CAMPO que exibem, na montagem da
    # tela, e simplesmente ignorados se o módulo não estiver instalado.
    _GZ_BOTOES_OCULTOS_PACIENTE = (
        "opportunity_count", "sale_order_count", "employees_count")

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == "form":
            for campo in self._GZ_BOTOES_OCULTOS_PACIENTE:
                for botao in arch.xpath(
                        "//div[@name='button_box']/button[.//field[@name='%s']]"
                        % campo):
                    atual = botao.get("invisible")
                    botao.set("invisible", "(%s) or is_paciente" % atual
                              if atual else "is_paciente")
            self._gz_ordenar_botoes_paciente(arch)
        return arch, view

    # Ordem dos botões do PACIENTE (26/09/2026, definida pelo Geovane). As
    # sete primeiras ficam na linha principal; o resto vai para o "Mais".
    # Cada item: (xpath relativo à caixa de botões, só de paciente?).
    # Os "só de paciente" já são invisíveis para os demais contatos, então
    # movê-los não muda a ordem de ninguém mais. Documentos vale para
    # QUALQUER contato: é DUPLICADO — a cópia na posição do paciente, o
    # original onde estava, cada um visível para o seu público.
    _GZ_ORDEM_PACIENTE = (
        ("button[@name='action_capturar_foto_camera']", True),
        ("button[@name='action_ver_consultas_paciente']", True),
        ("button[@name='action_ver_agendamentos']", True),
        ("button[@name='action_ver_prescricoes']", True),
        ("button[@name='action_ver_exames']", True),
        ("button[@name='action_gz_imprimir_prontuario']", True),
        ("button[@name='action_gz_abrir_documentos']", False),
        ("button[@name='action_gz_ver_consentimentos']", True),
        ("button[@name='action_gz_ver_autorizacoes']", True),
        ("button[.//field[@name='gz_pontos_saldo']]", True),
        ("button[.//field[@name='gz_indicacao_count']]", True),
    )

    @api.model
    def _gz_ordenar_botoes_paciente(self, arch):
        import copy
        caixas = arch.xpath("//div[@name='button_box']")
        if not caixas:
            return
        caixa = caixas[0]
        posicao = 0
        for caminho, so_paciente in self._GZ_ORDEM_PACIENTE:
            achados = caixa.xpath(caminho)
            if not achados:
                continue          # módulo ausente ou botão renomeado
            botao = achados[0]
            if not so_paciente:
                atual = botao.get("invisible")
                copia = copy.deepcopy(botao)
                copia.set("invisible", "(%s) or not is_paciente" % atual
                          if atual else "not is_paciente")
                botao.set("invisible", "(%s) or is_paciente" % atual
                          if atual else "is_paciente")
                botao = copia
            else:
                caixa.remove(botao)
            caixa.insert(posicao, botao)
            posicao += 1

    def _gz_dominio_agendamentos(self):
        """Agendados de HOJE em diante, no fuso da clínica (26/09/2026).

        Hoje inteiro entra — quem está atrasado para o horário da manhã
        ainda pode ser remarcado.

        "Hoje" é o da FILIAL (`res.company._gz_fuso()`), não o do usuário
        (upgrade clínico, A12): com `context_today` o usuário em UTC via,
        depois das 21h, o "hoje" do dia seguinte e perdia os agendados da
        noite."""
        from datetime import datetime, time
        import pytz
        fuso = self.env.company._gz_fuso()
        hoje = pytz.UTC.localize(fields.Datetime.now()).astimezone(fuso).date()
        inicio = fuso.localize(datetime.combine(hoje, time.min)).astimezone(
            pytz.UTC).replace(tzinfo=None)
        return [("paciente_id", "in", self.ids), ("estado", "=", "agendada"),
                ("data_hora", ">=", inicio)]

    def _compute_gz_agendamento_count(self):
        pacientes = self.filtered(lambda p: p.id and p.is_paciente)
        (self - pacientes).gz_agendamento_count = 0
        if not pacientes:
            return
        grupos = self.env["gz.clinica.consulta"]._read_group(
            pacientes._gz_dominio_agendamentos(), ["paciente_id"],
            ["__count"])
        contagem = {paciente.id: total for paciente, total in grupos}
        for rec in pacientes:
            rec.gz_agendamento_count = contagem.get(rec.id, 0)

    def action_ver_agendamentos(self):
        """Os atendimentos futuros, com Reagendar e Cancelar na própria
        linha — o caminho da remarcação sem abrir consulta por consulta."""
        self.ensure_one()
        acao = self._gz_acao_do_paciente(
            "gz_clinica.action_paciente_agendamentos")
        acao["name"] = _("Agendamentos de %s") % self.name
        acao["domain"] = self._gz_dominio_agendamentos()
        return acao

    def _gz_acao_do_paciente(self, xmlid):
        """Ação REGISTRADA (com `path`), filtrada por este paciente.

        26/09/2026: o domínio vai já resolvido para o clique; a ação
        registrada guarda o mesmo filtro por active_id, que é o que vale
        quando a página é recarregada pela URL."""
        acao = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        acao["domain"] = [("paciente_id", "=", self.id)]
        acao["context"] = {"default_paciente_id": self.id,
                           "active_id": self.id}
        return acao

    # ── Ações (smart buttons) ──

    def action_agendar_consulta_paciente(self):
        """Abre a tela de agendamento já com o paciente pré-selecionado."""
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_agendar_consulta_paciente", self.env.uid)
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Agendar Consulta"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "form",
            "context": {"default_paciente_id": self.id},
        }

    def action_ver_consultas_paciente(self):
        self.ensure_one()
        return self._gz_acao_do_paciente("gz_clinica.action_paciente_consultas")

    def action_ver_prescricoes(self):
        self.ensure_one()
        return self._gz_acao_do_paciente("gz_clinica.action_paciente_prescricoes")

    def action_ver_exames(self):
        self.ensure_one()
        return self._gz_acao_do_paciente("gz_clinica.action_paciente_exames")

    @api.model
    def _get_import_templates(self):
        """Registra o botão 'Baixar modelo' na tela de importação de
        contatos. Odoo 19 chama esse método ao abrir /import/csv e exibe
        os templates retornados como botão logo abaixo do 'Precisa de
        ajuda?'.

        Usa o contexto pra decidir qual modelo oferecer:
          - default_is_paciente=True → template de Pacientes
          - default_is_convenio=True → template de Convênios
          - senão → mostra ambos"""
        default_paciente = self.env.context.get("default_is_paciente")
        default_convenio = self.env.context.get("default_is_convenio")

        template_paciente = {
            "label": "Baixar modelo para Pacientes",
            "template": "/gz_clinica/static/src/import_templates/modelo_import_pacientes.xlsx",
        }
        template_convenio = {
            "label": "Baixar modelo para Convênios",
            "template": "/gz_clinica/static/src/import_templates/modelo_import_convenios.xlsx",
        }

        if default_paciente:
            return [template_paciente]
        if default_convenio:
            return [template_convenio]
        # Contexto genérico (importação de contato comum) → oferece os dois,
        # somados aos templates nativos que outros módulos já registram.
        return [template_paciente, template_convenio] + super()._get_import_templates()

    def action_capturar_foto_camera(self):
        """Abre a captura de foto pela camera em um modal DENTRO do Odoo.

        Usa ir.actions.client com target="new": o action_service embrulha
        o componente OWL num ActionDialog automaticamente. Ao fechar o
        dialogo, o onClose do botao recarrega o registro e a foto nova
        aparece sem reload da pagina.

        Requer HTTPS (ou localhost) - navegadores so liberam getUserMedia
        em contexto seguro. O componente detecta e avisa em PT-BR.
        """
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "gz_clinica.captura_foto",
            "name": _("Capturar foto - %s", self.name or _("Paciente")),
            "target": "new",
            "params": {
                "res_model": "res.partner",
                "res_id": self.id,
                "field": "image_1920",
                "record_name": self.name or "",
            },
            "context": {
                "dialog_size": "large",
                "footer": False,
            },
        }

    def unlink(self):
        """Proteção contra deleção de paciente que já tem histórico clínico.
        Se for apenas paciente sem consultas, permite. Caso contrário,
        exige arquivamento (active=False) — o registro fica preservado
        conforme CFM 1.821/2007 (prontuário 20 anos)."""
        for rec in self:
            if rec.is_paciente:
                # QUALQUER consulta — inclusive falta, cancelamento e
                # agendamento — e qualquer documento clínico (decisão de
                # 23/09/2026: "jamais perder os dados"). Faltas alimentam
                # o limite de uso; receita e termo avulsos são prontuário.
                consultas = self.env["gz.clinica.consulta"].with_context(
                    active_test=False).search_count(
                    [("paciente_id", "=", rec.id)])
                for modelo in ("gz.clinica.prescricao", "gz.clinica.exame",
                               "gz.clinica.atestado",
                               "gz.clinica.consentimento",
                               # apagar o paciente levaria o histórico
                               # em cascata, por baixo da trava deles
                               "gz.clinica.paciente.doenca",
                               "gz.clinica.paciente.vacina"):
                    consultas += self.env[modelo].sudo().search_count(
                        [("paciente_id", "=", rec.id)])
                if consultas > 0:
                    raise UserError(_(
                        "Não é possível deletar o paciente '%s' porque ele "
                        "possui %d registro(s) de agenda ou clínico(s).\n\n"
                        "A legislação (CFM 1.821/2007) exige guarda do "
                        "prontuário por no mínimo 20 anos.\n\n"
                        "Se necessário, use 'Arquivar' (desmarque o campo "
                        "'Ativo') — os dados ficam preservados mas o paciente "
                        "some das listas ativas."
                    ) % (rec.name, consultas))
        return super().unlink()


class EstiloVida(models.Model):
    _name = "gz.clinica.estilo.vida"
    _description = "Estilo de Vida do Paciente"

    paciente_id = fields.Many2one(
        "res.partner", required=True, ondelete="cascade",
        domain=[("is_paciente", "=", True)],
    )
    fumante = fields.Selection(
        [("nunca", "Nunca fumou"), ("ex", "Ex-fumante"), ("atual", "Fumante")],
        string="Tabagismo", help="Condição atual quanto ao tabaco.")
    cigarros_dia = fields.Integer("Cigarros por Dia", help="Média de cigarros por dia, para fumantes.")
    consome_alcool = fields.Selection(
        [("nunca", "Nunca"), ("social", "Socialmente"), ("frequente", "Frequentemente")],
        string="Consumo de Álcool", help="Frequência de consumo de bebida alcoólica.")
    pratica_exercicio = fields.Boolean("Pratica Exercício Físico", help="O paciente pratica atividade física regular.")
    frequencia_exercicio = fields.Char("Frequência do Exercício", help="Quantas vezes por semana e qual atividade.")
    tipo_dieta = fields.Selection(
        [("comum", "Comum"), ("vegetariana", "Vegetariana"),
         ("vegana", "Vegana"), ("restricao", "Com Restrição Médica")],
        string="Tipo de Dieta", help="Padrão alimentar declarado.")
    horas_sono = fields.Float("Horas de Sono por Noite", help="Média de horas de sono por noite.")
    uso_drogas = fields.Boolean("Uso de Drogas Recreativas", help="Uso de drogas recreativas declarado pelo paciente. Dado sensível.")
    observacoes = fields.Text("Observações", help="Detalhes sobre os hábitos.")


class Socioeconomico(models.Model):
    _name = "gz.clinica.socioeconomico"
    _description = "Pesquisa Socioeconômica do Paciente"

    paciente_id = fields.Many2one(
        "res.partner", required=True, ondelete="cascade",
        domain=[("is_paciente", "=", True)],
    )
    escolaridade = fields.Selection(
        [("fundamental_inc", "Fundamental Incompleto"),
         ("fundamental", "Fundamental Completo"),
         ("medio_inc", "Médio Incompleto"),
         ("medio", "Médio Completo"),
         ("superior_inc", "Superior Incompleto"),
         ("superior", "Superior Completo"),
         ("pos", "Pós-graduação")],
        string="Escolaridade", help="Maior nível de escolaridade concluído.")
    ocupacao = fields.Char("Ocupação/Profissão", help="Campo antigo, mantido para dados existentes.")   # legado: mantido pra não quebrar dados existentes; escondido da view
    veiculo_proprio = fields.Selection(
        [("carro", "Carro"), ("moto", "Moto"), ("ambos", "Carro e Moto"),
         ("nenhum", "Não possui")],
        string="Veículo Próprio", help="Meio de transporte próprio — ajuda a entender acesso às unidades.")
    renda_familiar = fields.Selection(
        [("ate_1sm", "Até 1 SM"), ("1_3sm", "1 a 3 SM"),
         ("3_5sm", "3 a 5 SM"), ("5_10sm", "5 a 10 SM"),
         ("mais_10sm", "Mais de 10 SM")],
        string="Renda Familiar", help="Faixa de renda da família em salários mínimos.")
    tipo_moradia = fields.Selection(
        [("propria", "Própria"), ("alugada", "Alugada"),
         ("cedida", "Cedida"), ("financiada", "Financiada")],
        string="Tipo de Moradia", help="Situação da moradia.")
    condicoes_saneamento = fields.Selection(
        [("adequado", "Adequado"), ("parcial", "Parcial"), ("precario", "Precário")],
        string="Saneamento", help="Condição de saneamento da residência.")
    pessoas_residencia = fields.Integer("Nº de Pessoas na Residência", help="Quantas pessoas moram na casa.")
    observacoes = fields.Text("Observações", help="Observações da pesquisa.")
