# -*- coding: utf-8 -*-
"""A unidade consumidora como registro, não como texto digitado.

**O problema.** `paciente_convenio.numero_identificacao` era `Char`
livre. O relatório real da CERGAPA tem 213 UCs com formatos de 9 a 12
caracteres — `996.091-30`, `3.249.091-84`, `4.412.091-01`. Digitar isso
à mão erra, e o erro só aparece na conciliação do mês seguinte, quando
a UC não casa e o associado some da remessa.

**A UC vem da cooperativa.** Ela é a chave do cadastro de energia, e a
Convsul não a inventa — recebe. Então ela deve nascer da remessa
importada e ser ESCOLHIDA no cadastro, nunca escrita.

**Comparação por dígitos.** `996.091-30` e `0996.091-30` são a mesma
UC; como texto, são duas. `numero_digitos` guarda só os algarismos e é
o campo indexado que casa — mesmo raciocínio do sinal de CNPJ em
`mcp_banco.py`.

**Não substitui `numero_identificacao`.** O campo antigo vira espelho
do número da UC: o que já lê ele — remessa, portal, relatórios —
continua funcionando. Trocar tudo de uma vez seria mexer em oito
lugares para resolver um.
"""
import base64
import io
import logging
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)


#: Palavras que não distinguem pessoa nenhuma.
#:
#: "João DA Silva" e "João Silva" são a mesma pessoa, e contar o "da"
#: como token faria a comparação depender de quem digitou.
CONECTIVOS = {"de", "da", "do", "das", "dos", "e",
              "di", "du", "del", "van", "von", "y"}


def tokens_do_nome(nome):
    """Palavras significativas de um nome, sem acento e em maiúscula.

    Descarta acento porque a cooperativa manda "ADAO" e o cadastro tem
    "Adão"; e descarta palavras de uma letra porque abreviação
    ("ADAO N FELICIANO") não deveria contar como divergência.
    """
    texto = unicodedata.normalize("NFKD", (nome or "").upper())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^A-Z ]", " ", texto)
    return {t for t in texto.split()
            if len(t) > 1 and t.lower() not in CONECTIVOS}


def nomes_batem(a, b, minimo=2):
    """Dois nomes são plausivelmente da mesma pessoa?

    **Dois tokens em comum**, e o critério foi escolhido testando casos
    reais do relatório da CERGAPA:

    - "Adao Feliciano" × "ADAO NUNCIO FELICIANO" → 2, bate
    - "ADAO N FELICIANO" × "ADAO NUNCIO FELICIANO" → 2, bate
    - "Maria Luiza Zomer" × "GEOVANE ZOMER" → 1, avisa (cônjuge)
    - "Pedro Alves" × "ANDRE KONS" → 0, avisa

    Exigir igualdade completa acusaria toda abreviação, e o operador
    aprenderia a ignorar o aviso — que é o pior desfecho possível para
    uma verificação.

    Nome com um token só (raro) cai no `min`: aí basta ele bater.
    """
    ta, tb = tokens_do_nome(a), tokens_do_nome(b)
    if not ta or not tb:
        return True          # sem dado para comparar, não acusa
    return len(ta & tb) >= min(minimo, len(ta), len(tb))


def so_digitos(valor):
    """Os algarismos, e nada mais.

    Função de módulo e não método: é chamada de dentro de `create`,
    de `compute` e do importador, e um helper de instância obrigaria a
    ter um recordset à mão em todos eles.
    """
    return re.sub(r"\D", "", str(valor or ""))


def uc_chave(valor):
    """A CHAVE da UC: os dígitos sem os zeros à esquerda (P1 da onda 1, porte do `uc_chave` do 20).

    `0996.091-30` e `996.091-30` são a MESMA conta de luz (a cooperativa às vezes manda o zero, às
    vezes não), mas `so_digitos` sozinho daria `099609130` e `99609130`. É por esta chave que a
    regra "um titular por UC" (`vinculo_uc_titular.py`, `gz_uc_chave`) e a remessa casam a UC.
    `numero_digitos` da UC importada continua com os zeros (o `_uc_unica` da lista não muda).

    A pré-migração 19.0.85.6.0 faz a MESMA conta em SQL
    (`NULLIF(ltrim(regexp_replace(x, '\\D', '', 'g'), '0'), '')`)."""
    return so_digitos(valor).lstrip("0")


class GzClinicaUC(models.Model):
    """Unidade consumidora de uma cooperativa de energia."""

    _name = "gz.clinica.uc"
    _description = "Unidade consumidora"
    _order = "cooperativa_id, numero"
    _rec_name = "numero"

    numero = fields.Char(
        string="Número da UC", required=True, index=True,
        help="Como a cooperativa escreve, com pontos e hífen. A "
             "comparação é feita pelos dígitos, então o formato não "
             "impede o casamento.")
    numero_digitos = fields.Char(
        string="Dígitos", compute="_compute_digitos", store=True,
        index=True, readonly=True,
        help="Só os algarismos. É por aqui que a remessa casa com o "
             "cadastro — `996.091-30` e `0996.091-30` seriam UCs "
             "diferentes se comparadas como texto.")
    cooperativa_id = fields.Many2one(
        "res.partner", string="Cooperativa", required=True, index=True,
        ondelete="restrict", domain=[("is_convenio", "=", True)], help="Cooperativa que cobra esta UC na conta de energia.")

    #: O nome que a COOPERATIVA tem, que pode não ser o do associado.
    #:
    #: Guardado para conferência humana — nunca para casar registro.
    #: Acento, abreviação e homônimo quebram o casamento por nome, e foi
    #: por isso que a conciliação usa UC.
    consumidor = fields.Char(
        string="Consumidor (cooperativa)",
        help="Como está no cadastro da cooperativa. Serve para conferir "
             "a olho; o casamento é sempre pela UC.")

    municipio = fields.Char( help="Município da UC, conforme a remessa da cooperativa.")
    bairro = fields.Char( help="Bairro da UC, conforme a remessa.")
    rota = fields.Char( help="Rota de leitura da cooperativa.")
    sequencia_leitura = fields.Char(string="Seq. de leitura", help="Sequência de leitura da cooperativa.")
    grupo_faturamento = fields.Char(string="Grupo de faturamento", help="Grupo de faturamento da cooperativa.")

    valor_remessa = fields.Monetary(
        string="Último valor cobrado",
        help="Quanto a cooperativa descontou na última remessa. É ele "
             "que revela quantas pessoas há na UC.")
    competencia_remessa = fields.Char(string="Competência", help="Última competência em que a UC veio na remessa.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id)

    pessoas_esperadas = fields.Integer(
        string="Pessoas cobradas", compute="_compute_conferencia",
        store=True,
        help="Deduzido do valor: R$ 72 com mensalidade de R$ 36 são "
             "duas pessoas.")
    vinculo_ids = fields.One2many(
        "gz.clinica.paciente.convenio", "uc_id", string="Cadastrados", help="Pessoas cadastradas nesta UC.")
    pessoas_cadastradas = fields.Integer(
        compute="_compute_conferencia", store=True, help="Pessoas com vínculo ativo nesta UC.")
    conferencia = fields.Selection(
        [("ok", "Confere"),
         ("faltam", "Faltam cadastrar"),
         ("sobram", "Cadastrados a mais"),
         ("sem_remessa", "Sem remessa"),
         ("sem_cadastro", "Ninguém cadastrado")],
        compute="_compute_conferencia", store=True,
        help="Compara quantas pessoas a cooperativa cobra com quantas "
             "estão cadastradas nesta UC.")


    # ── Campos que vinham da linha de remessa ───────────────────────
    #
    # **Unificado em 30/08/2026.** Havia dois menus —
    # "Remessas das cooperativas" e "Unidades consumidoras" — e a
    # linha da remessa guardava os MESMOS dados com outros nomes:
    # `uc`/`numero`, `nome`/`consumidor`, `valor`/`valor_remessa`.
    #
    # O objetivo, nas palavras de quem opera, é "ter a UC e o nome do
    # titular" — e com elas extrair ativos, inativos e a variação de
    # cooperados. Um envelope de importação por competência não
    # ajudava nisso; atrapalhava, porque a mesma UC aparecia em N
    # remessas e ninguém sabia qual era a atual.
    cpf = fields.Char(
        string="CPF do titular", index=True,
        help="Quando a cooperativa informa. Nem todas mandam — a "
             "conciliação usa a UC, que é a chave real.")
    situacao = fields.Selection(
        [("ativo", "Ativo"),
         ("cancelado", "Cancelado"),
         ("suspenso", "Suspenso")],
        string="Situação na cooperativa", default="ativo", index=True,
        help="Como a cooperativa classifica esta UC na última remessa. "
             "É o que permite o relatório de ativos e inativos.")
    dependentes_informados = fields.Integer(
        string="Dependentes na cooperativa",
        help="Quantos a cooperativa declara cobrar. Quando vazio, o "
             "sistema deduz pelo valor.")
    data_pagamento = fields.Date(
        string="Último repasse",
        help="Quando a cooperativa repassou a competência.")

    #: Histórico de competências desta UC.
    #:
    #: A UC é UMA e permanece; o que muda a cada mês é o valor, a
    #: situação e quantos dependentes. Guardar isso numa linha por
    #: competência preserva a série sem duplicar o cadastro — que era o
    #: defeito do desenho antigo.
    competencia_ids = fields.One2many(
        "gz.clinica.uc.competencia", "uc_id", string="Competências", help="Histórico mês a mês do que a cooperativa cobrou nesta UC.")

    active = fields.Boolean(default=True)

    _uc_unica = models.Constraint(
        "unique(cooperativa_id, numero_digitos)",
        "Esta UC já existe nesta cooperativa.")

    # ------------------------------------------------------------------
    @api.depends("numero")
    def _compute_digitos(self):
        for rec in self:
            rec.numero_digitos = so_digitos(rec.numero)

    @api.depends("valor_remessa", "vinculo_ids", "vinculo_ids.ativo",
                 "cooperativa_id.valor_mensalidade",
                 "cooperativa_id.valor_dependente")
    def _compute_conferencia(self):
        """Quantos a cooperativa cobra × quantos estão cadastrados.

        **A diferença é a informação mais útil da remessa.** UC cobrada
        a R$ 72 com uma pessoa cadastrada significa que falta um
        dependente — e é a recepção que descobre isso, hoje, ligando
        para o associado quando ele chega e o dependente não está.

        Nada é corrigido sozinho: a tela mostra e alguém decide. O
        contrário criaria cadastro que ninguém pediu.
        """
        for rec in self:
            mensalidade = rec.cooperativa_id.valor_mensalidade or 0.0
            ativos = rec.vinculo_ids.filtered("ativo")
            rec.pessoas_cadastradas = len(ativos)
            if not rec.valor_remessa or not mensalidade:
                rec.pessoas_esperadas = 0
                rec.conferencia = "sem_remessa"
                continue
            # `round` e não `int`: R$ 108 ÷ 36 pode dar 2.9999 em ponto
            # flutuante, e truncar diria que a cooperativa cobra dois
            # quando cobra três.
            dependente = rec.cooperativa_id.valor_dependente or 0.0
            if not dependente:
                # Dependentes INCLUÍDOS na mensalidade: o valor cobrado
                # não diz quantas pessoas há. Acusar "a mais" aqui seria
                # alerta falso em toda família com dependente — e alerta
                # que sempre dispara deixa de ser lido.
                rec.pessoas_esperadas = len(ativos) or 1
                rec.conferencia = "ok" if ativos else "sem_cadastro"
                continue
            rec.pessoas_esperadas = rec._gz_pessoas_pelo_valor(
                rec.valor_remessa, mensalidade, dependente)
            if not ativos:
                rec.conferencia = "sem_cadastro"
            elif rec.pessoas_cadastradas == rec.pessoas_esperadas:
                rec.conferencia = "ok"
            elif rec.pessoas_cadastradas < rec.pessoas_esperadas:
                rec.conferencia = "faltam"
            else:
                rec.conferencia = "sobram"

    @staticmethod
    def _gz_pessoas_pelo_valor(valor, titular, dependente):
        """Quantas pessoas o valor cobrado paga: 1 titular + N dependentes.

        **Por que não `valor ÷ mensalidade` (22/09/2026).** O convênio
        tem preço de titular e de dependente. Com titular a R$ 36 e
        dependente a R$ 18, a UC de R$ 72 (titular + 2) dava 72 ÷ 36 = 2
        — e a conferência acusava "cadastrados a mais" numa família em
        dia. É a mesma estrutura de `gz_mensalidade_da_familia`: uma
        fórmula só para a mesma pergunta.

        `round` e não `int`: R$ 108 ÷ 36 pode dar 2.9999 em ponto
        flutuante. Valor abaixo de um titular conta como um — é cobrança
        parcial, e o que importa aqui é se há gente cadastrada a mais.
        """
        if not valor or not titular:
            return 0
        if valor <= titular or not dependente:
            return max(1, round(valor / titular))
        return 1 + round((valor - titular) / dependente)

    @api.constrains("numero")
    def _check_numero(self):
        for rec in self:
            if not so_digitos(rec.numero):
                raise ValidationError(_(
                    "A UC %r não tem nenhum dígito. Informe o número "
                    "como a cooperativa escreve."
                ) % rec.numero)


    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        """Importar com competência grava o histórico junto.

        Sem isto, a planilha preencheria `valor_remessa` e
        `competencia_remessa` na UC e a série ficaria vazia — e a série
        é o que responde "quantos entraram e saíram este mês", que é o
        motivo de a unificação existir.
        """
        registros = super().create(vals_list)
        registros._gz_registrar_competencia()
        return registros

    def write(self, vals):
        """Reimportar a mesma UC atualiza a competência, não duplica.

        É o comportamento que uma planilha reenviada precisa ter — e o
        oposto do que a remessa fazia, que criava um envelope novo a
        cada importação.
        """
        resultado = super().write(vals)
        # `gz_registrar` escreve de volta na UC para espelhar a
        # competência mais recente — sem esta guarda, aquele write
        # dispararia este de novo, em ciclo.
        if vals.get("competencia_remessa") and not \
                gz_marca(self.env, "gz_espelhando_competencia"):
            self._gz_registrar_competencia()
        return resultado

    def _gz_registrar_competencia(self):
        """Espelha os campos da última competência no histórico."""
        Competencia = self.env["gz.clinica.uc.competencia"].sudo()
        for rec in self:
            if not rec.competencia_remessa:
                continue
            Competencia.gz_registrar(
                rec, rec.competencia_remessa,
                valor=rec.valor_remessa,
                situacao=rec.situacao or "ativo",
                dependentes=rec.dependentes_informados,
                data_pagamento=rec.data_pagamento)

    # ------------------------------------------------------------------
    @api.model
    def gz_localizar(self, numero, cooperativa, criar=False, **extra):
        """Acha a UC pelos DÍGITOS, criando se pedido.

        Usado pelo importador da remessa: cada linha traz uma UC, e a
        maioria já existe. Casar por dígitos evita criar duplicata
        quando a cooperativa muda a formatação entre um mês e outro —
        o que acontece.
        """
        digitos = so_digitos(numero)
        if not digitos or not cooperativa:
            return self.browse()
        uc = self.search([
            ("cooperativa_id", "=", cooperativa.id),
            ("numero_digitos", "=", digitos),
        ], limit=1)
        if uc or not criar:
            return uc
        vals = {"numero": (numero or "").strip(),
                "cooperativa_id": cooperativa.id}
        vals.update({k: v for k, v in extra.items() if v})
        return self.create(vals)


    # ------------------------------------------------------------------
    # SEM `@api.model` (08/09/2026): botão de view manda os ids como
    # posicional. Terceira ocorrência do mesmo nome de método na
    # clínica — as três tinham o defeito.
    @api.private
    def action_gz_baixar_modelo(self):
        """Planilha em branco para importar UCs de uma cooperativa.

        **Substitui o modelo da remessa.** Havia dois menus e dois
        modelos de planilha; o objetivo, nas palavras de quem opera, é
        "ter a UC e o nome do titular" — e um envelope de importação
        por competência não ajudava nisso.

        A coluna `cooperativa_id` traz o identificador externo, como o
        import nativo do Odoo espera. A aba de instruções lista os
        identificadores das cooperativas cadastradas, para quem
        preenche não precisar adivinhar.
        """
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
        except ImportError:
            raise UserError(_(
                "A biblioteca openpyxl não está disponível nesta "
                "instalação."))

        colunas = [
            ("numero", "Número da UC", True, "3.249.091-84",
             "Como a cooperativa escreve, com pontos e hífen. A "
             "comparação é por dígitos, então o formato não impede o "
             "casamento — e reimportar com outra formatação NÃO cria "
             "UC duplicada."),
            ("cooperativa_id", "Cooperativa (ID externo)", True,
             "__export__.res_partner_42",
             "Identificador externo da cooperativa. A aba Cooperativas "
             "traz os das já cadastradas — copie de lá."),
            ("consumidor", "Nome do titular", False,
             "ADAO NUNCIO FELICIANO",
             "Como está no cadastro da cooperativa. Serve para "
             "conferência humana; o casamento é sempre pela UC."),
            ("cpf", "CPF do titular", False, "12345678900",
             "Só números. Quando a cooperativa não manda, deixe vazio."),
            ("competencia_remessa", "Competência", False, "07/2026",
             "Mês de referência do valor. Preenchendo, o sistema grava "
             "o histórico e permite comparar meses."),
            ("valor_remessa", "Valor cobrado", False, "72,00",
             "Total descontado na conta de energia. É ele que revela "
             "quantas pessoas há na UC: R$ 72 com mensalidade de R$ 36 "
             "são duas."),
            ("situacao", "Situação", False, "ativo",
             "ativo, cancelado ou suspenso. Vazio vale como ativo. É "
             "o que permite o relatório de ativos e inativos."),
            ("dependentes_informados", "Dependentes", False, "1",
             "Quantos a cooperativa cobra além do titular. Vazio: o "
             "sistema deduz pelo valor."),
            ("data_pagamento", "Repasse", False, "10/08/2026",
             "Quando a cooperativa repassou. Opcional."),
            ("municipio", "Município", False, "Içara", ""),
            ("bairro", "Bairro", False, "Centro", ""),
            ("rota", "Rota", False, "12", ""),
        ]

        livro = Workbook()
        aba = livro.active
        aba.title = "Unidades consumidoras"
        cabecalho = Font(bold=True, color="FFFFFF")
        obrig = PatternFill("solid", fgColor="0F6E56")
        opc = PatternFill("solid", fgColor="6E7E76")

        for col, (tecnico, rotulo, obrigatoria, exemplo, _aj) in enumerate(
                colunas, start=1):
            c = aba.cell(row=1, column=col, value=rotulo)
            c.font = cabecalho
            c.fill = obrig if obrigatoria else opc
            c.alignment = Alignment(horizontal="center")
            aba.cell(row=2, column=col, value=tecnico).font = Font(bold=True)
            aba.cell(row=3, column=col, value=exemplo)
            aba.column_dimensions[c.column_letter].width = max(
                len(rotulo) + 4, 18)

        aba.cell(row=4, column=1, value=(
            "APAGUE A LINHA 3 (exemplo) e cole seus dados a partir "
            "daqui. NÃO apague a linha 2.")).font = Font(
                bold=True, color="993C1D")

        # ── Aba com os IDs das cooperativas ─────────────────────────
        #
        # Sem ela, quem preenche precisa abrir a lista de contatos,
        # ativar o modo desenvolvedor e achar o identificador externo
        # de cada uma. É o passo em que a importação costuma morrer.
        coops = livro.create_sheet("Cooperativas")
        coops.column_dimensions["A"].width = 46
        coops.column_dimensions["B"].width = 40
        for col, titulo in enumerate(["Cooperativa", "ID externo"], start=1):
            c = coops.cell(row=1, column=col, value=titulo)
            c.font = cabecalho
            c.fill = obrig
        linha = 2
        for parceiro in self.env["res.partner"].sudo().search(
                [("is_convenio", "=", True)], order="name"):
            externo = parceiro.get_external_id().get(parceiro.id) or ""
            if not externo:
                # Sem ID externo o Odoo cria um ao exportar; aqui
                # geramos para a planilha ser utilizável de imediato.
                externo = self.env["ir.model.data"]._update_xmlids([{
                    "xml_id": "__gz_uc__.res_partner_%s" % parceiro.id,
                    "record": parceiro,
                    "noupdate": True,
                }]) or "__gz_uc__.res_partner_%s" % parceiro.id
                externo = "__gz_uc__.res_partner_%s" % parceiro.id
            coops.cell(row=linha, column=1, value=parceiro.display_name)
            coops.cell(row=linha, column=2, value=externo)
            linha += 1

        guia = livro.create_sheet("Instruções")
        for larg, letra in ((28, "A"), (14, "B"), (26, "C"), (74, "D")):
            guia.column_dimensions[letra].width = larg
        for col, titulo in enumerate(
                ["Coluna (nome técnico)", "Obrigatória", "Exemplo",
                 "O que é"], start=1):
            c = guia.cell(row=1, column=col, value=titulo)
            c.font = cabecalho
            c.fill = obrig
        for n, (tecnico, rotulo, obrigatoria, exemplo, ajuda) in enumerate(
                colunas, start=2):
            guia.cell(row=n, column=1, value="%s (%s)" % (rotulo, tecnico))
            guia.cell(row=n, column=2,
                      value="sim" if obrigatoria else "não")
            guia.cell(row=n, column=3, value=exemplo)
            cel = guia.cell(row=n, column=4, value=ajuda)
            cel.alignment = Alignment(wrap_text=True, vertical="top")

        fim = len(colunas) + 3
        guia.cell(row=fim, column=1, value="Como importar").font = Font(
            bold=True)
        guia.cell(row=fim + 1, column=1, value=(
            "Favoritos → Importar registros, na própria lista de "
            "Unidades consumidoras.\n\n"
            "REIMPORTAR a mesma UC não duplica: o sistema casa pelos "
            "dígitos do número, então mudar a formatação não cria "
            "registro novo.\n\n"
            "Para atualizar o mês seguinte, reenvie a planilha com a "
            "competência nova — o histórico de cada UC fica guardado, "
            "e é dele que saem os relatórios de ativos e inativos."))
        guia.cell(row=fim + 1, column=1).alignment = Alignment(
            wrap_text=True, vertical="top")
        guia.merge_cells(start_row=fim + 1, start_column=1,
                         end_row=fim + 1, end_column=4)

        fluxo = io.BytesIO()
        livro.save(fluxo)
        anexo = self.env["ir.attachment"].create({
            "name": "modelo-unidades-consumidoras.xlsx",
            "type": "binary",
            "datas": base64.b64encode(fluxo.getvalue()),
            "mimetype": ("application/vnd.openxmlformats-officedocument."
                         "spreadsheetml.sheet"),
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % anexo.id,
            "target": "self",
        }

    def action_gz_ver_cadastrados(self):
        """Abre os vínculos desta UC.

        Método no MODELO e não `active_id` no contexto da view: nome que
        não é campo do modelo aborta a instalação no Odoo 19.
        """
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cadastrados na UC %s") % self.numero,
            "res_model": "gz.clinica.paciente.convenio",
            "domain": [("uc_id", "=", self.id)],
            "view_mode": "list,form",
        }


class GzClinicaPacienteConvenio(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    uc_id = fields.Many2one(
        "gz.clinica.uc", string="Unidade consumidora",
        ondelete="restrict", index=True,
        help="Escolha da lista importada da cooperativa. Se a UC não "
             "aparece, importe a remessa do mês antes de cadastrar — "
             "digitar o número à mão é como o cadastro sai errado.")

    #: Alerta de nome divergente. NÃO bloqueia.
    #:
    #: A UC pode legitimamente estar no nome do cônjuge, do pai, de quem
    #: assinou a conta de luz — bloquear travaria cadastro correto e
    #: mandaria a recepção resolver por fora.
    #:
    #: Mas divergência costuma significar UC TROCADA, e o custo de
    #: descobrir isso só na conciliação do mês seguinte é alto: o
    #: associado some da remessa e ninguém sabe por quê.
    #:
    #: Só para TITULAR: dependente com nome diferente do consumidor é o
    #: caso NORMAL, e acusar aí treinaria o operador a ignorar o aviso.
    gz_alerta_titular = fields.Char(
        string="Conferir titular", compute="_compute_gz_alerta_titular",
        help="Aparece quando o nome do cadastro não parece o mesmo do "
             "consumidor que a cooperativa informou para esta UC.")

    @api.depends("uc_id", "uc_id.consumidor", "paciente_id",
                 "paciente_id.name", "tipo_titularidade")
    def _compute_gz_alerta_titular(self):
        for rec in self:
            rec.gz_alerta_titular = False
            if rec.tipo_titularidade != "titular":
                continue
            consumidor = rec.uc_id.consumidor
            if not consumidor or not rec.paciente_id:
                continue
            if not nomes_batem(rec.paciente_id.name, consumidor):
                rec.gz_alerta_titular = _(
                    "A cooperativa informa %(consumidor)s como "
                    "consumidor desta UC. Confira se a UC está certa — "
                    "ou se a conta está no nome de outra pessoa da "
                    "família."
                ) % {"consumidor": consumidor}

    @api.onchange("uc_id", "tipo_titularidade")
    def _onchange_gz_conferir_titular(self):
        """Avisa na hora da escolha, não só depois de salvar.

        `warning` do onchange, e não `ValidationError`: a pessoa vê,
        decide, e salva se estiver certo. É a diferença entre ajudar e
        atrapalhar.
        """
        if self.tipo_titularidade != "titular":
            return
        consumidor = self.uc_id.consumidor
        if not consumidor or not self.paciente_id:
            return
        if not nomes_batem(self.paciente_id.name, consumidor):
            return {"warning": {
                "title": _("Confira o titular da UC"),
                "message": _(
                    "A UC %(uc)s está em nome de %(consumidor)s na "
                    "cooperativa, e o cadastro é de %(paciente)s.\n\n"
                    "Isso é normal quando a conta de energia está no "
                    "nome de outra pessoa da família. Mas confira se a "
                    "UC não foi trocada — o erro só apareceria na "
                    "conciliação do mês que vem."
                ) % {"uc": self.uc_id.numero,
                     "consumidor": consumidor,
                     "paciente": self.paciente_id.name},
            }}

    @api.onchange("uc_id")
    def _onchange_uc_id(self):
        """A UC preenche o número e a cooperativa.

        Resolve o problema de ordem que aparecia ao cadastrar o
        dependente ANTES do titular: a UC existe desde a importação, e
        não depende de haver um vínculo de titular para copiar dela.
        """
        if not self.uc_id:
            return
        self.numero_identificacao = self.uc_id.numero
        if not self.convenio_id:
            self.convenio_id = self.uc_id.cooperativa_id

    @api.constrains("uc_id", "convenio_id")
    def _check_uc_coerente(self):
        """A UC tem que ser da cooperativa do vínculo.

        Sem isto, dá para ligar um associado da Cergapa a uma UC da
        Aliança — e a remessa de nenhuma das duas fecharia.
        """
        for rec in self:
            if rec.uc_id and rec.convenio_id and \
                    rec.uc_id.cooperativa_id != rec.convenio_id:
                raise ValidationError(_(
                    "A UC %(uc)s é da %(dona)s, mas o vínculo é com "
                    "%(conv)s."
                ) % {"uc": rec.uc_id.numero,
                     "dona": rec.uc_id.cooperativa_id.display_name,
                     "conv": rec.convenio_id.display_name})


class GzClinicaUcCompetencia(models.Model):
    """O que a cooperativa cobrou desta UC em cada mês.

    **Por que existe.** A UC é UMA e permanece; o que muda a cada
    competência é o valor, a situação e quantos dependentes.

    O desenho antigo guardava isso numa linha de remessa — e a mesma UC
    aparecia em N remessas, sem que ninguém soubesse qual era a atual.
    Aqui a UC é o registro principal e a competência é o histórico
    dela.

    **É o que responde às perguntas que interessam:** quantos ativos
    este mês, quantos entraram, quantos saíram. Sem a série, "diminuiu
    o número de cooperados" não tem como ser medido.
    """

    _name = "gz.clinica.uc.competencia"
    _description = "Competência da unidade consumidora"
    _order = "competencia desc, id desc"
    _rec_name = "competencia"

    uc_id = fields.Many2one(
        "gz.clinica.uc", string="Unidade consumidora", required=True,
        ondelete="cascade", index=True, help="UC a que a competência se refere.")
    cooperativa_id = fields.Many2one(
        related="uc_id.cooperativa_id", store=True, readonly=True, help="Cooperativa que informou a competência.")
    competencia = fields.Char(
        string="Competência", required=True, index=True,
        help="Mês de referência, no formato MM/AAAA.")
    valor = fields.Monetary(string="Valor cobrado", help="Valor cobrado na conta de energia nesta competência.")
    situacao = fields.Selection(
        [("ativo", "Ativo"), ("cancelado", "Cancelado"),
         ("suspenso", "Suspenso")],
        string="Situação", default="ativo", help="Situação informada pela cooperativa (ativo, cancelado, suspenso).")
    dependentes = fields.Integer(string="Dependentes", help="Dependentes cobrados nesta competência.")
    data_pagamento = fields.Date(string="Repasse", help="Quando a cooperativa repassou o valor.")
    currency_id = fields.Many2one(
        related="uc_id.currency_id", readonly=True)

    _competencia_unica = models.Constraint(
        "unique(uc_id, competencia)",
        "Esta UC já tem registro nesta competência.")

    @api.private
    @api.model
    def gz_registrar(self, uc, competencia, valor=0.0, situacao="ativo",
                     dependentes=0, data_pagamento=False):
        """Cria ou atualiza a competência, e atualiza a UC.

        **Idempotente:** reimportar a mesma competência corrige, não
        duplica. É o comportamento que uma planilha reenviada precisa
        ter — e o oposto do que a remessa fazia, que criava um envelope
        novo a cada importação.
        """
        if not uc or not competencia:
            return self.browse()
        registro = self.sudo().search([
            ("uc_id", "=", uc.id),
            ("competencia", "=", competencia),
        ], limit=1)
        vals = {
            "valor": valor or 0.0,
            "situacao": situacao or "ativo",
            "dependentes": dependentes or 0,
            "data_pagamento": data_pagamento or False,
        }
        if registro:
            registro.write(vals)
        else:
            vals.update({"uc_id": uc.id, "competencia": competencia})
            registro = self.sudo().create(vals)

        # A UC guarda a competência MAIS RECENTE — é ela que a tela
        # mostra e a conferência usa. Reimportar mês antigo não deve
        # sobrescrever o atual.
        mais_recente = self.sudo().search(
            [("uc_id", "=", uc.id)], order="competencia desc", limit=1)
        if mais_recente == registro:
            uc.sudo().with_context(
                gz_espelhando_competencia=MARCA).write({
                "valor_remessa": registro.valor,
                "competencia_remessa": registro.competencia,
                "situacao": registro.situacao,
                "dependentes_informados": registro.dependentes,
                "data_pagamento": registro.data_pagamento,
            })
        return registro
