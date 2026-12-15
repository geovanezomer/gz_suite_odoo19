# -*- coding: utf-8 -*-
"""Catálogo de exames — o que a clínica pode pedir.

**Por que um modelo novo.** `gz.clinica.exame` é o PEDIDO: tem
paciente, consulta, estado e resultado. O que faltava era a lista do
que existe para pedir — e por isso `tipo_exame` era `Char` livre, com o
médico digitando o nome.

Consequência do texto livre, apontada na varredura de 30/08/2026: não
havia como ligar o exame à coparticipação do convênio, nem responder
"quais exames mais pedimos".

**Catálogo separado de `gz.clinica.procedimento`, e sem elo entre
eles.** A primeira versão tinha `procedimento_id` ligando exame a
procedimento faturável — foi erro meu, por analogia com o faturamento.

A Convsul **não vende exame e não tem laboratório**:

> "O paciente recebe a indicação de fazer o exame pelo médico, sai do
> consultório com o pedido, escolhe qualquer laboratório que desejar e
> depois retorna com os resultados. Não temos contato com essa parte."

Exame é **indicação**, não venda. Um campo ligando exame a procedimento
faturável convidava alguém a cobrar por algo que a clínica não executa.

**Os preços são para ESTUDO INTERNO.** Análise de mercado, comparação
com o que os parceiros praticam. Não aparecem em pedido, em portal, em
relatório de paciente nem em documento impresso — e a ACL reflete
isso.
"""
import base64
import io
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class GzClinicaExameCatalogo(models.Model):
    _name = "gz.clinica.exame.catalogo"
    _description = "Catálogo de exames"
    _order = "name"
    _rec_name = "name"

    name = fields.Char(
        string="Nome do exame", required=True, index=True, translate=False, help="Nome do exame no catálogo, usado para pedir sem digitar.")
    codigo = fields.Char(
        string="Código", index=True,
        help="Código do laboratório ou da tabela de referência. Pode "
             "repetir: 'TSH (DB)' e 'TSH (Urgente)' são o mesmo código "
             "com prazos diferentes.")
    categoria = fields.Selection(
        [("laboratorial", "Laboratorial"),
         ("imagem", "Imagem"),
         ("outro", "Outro")],
        string="Categoria", default="laboratorial", required=True, help="Categoria do exame.")

    # ── Preços de REFERÊNCIA — uso interno ───────────────────────────
    #
    # **Nada disto é cobrado.** A clínica não vende exame: o paciente
    # sai com o pedido e escolhe o laboratório que quiser.
    #
    # Servem para análise de mercado — saber o que o particular paga, o
    # que o parceiro externo cobra e o que a parceria interna
    # praticaria. É informação de negociação, não de faturamento.
    #
    # `groups` restringe a leitura ao gestor: o médico usa o catálogo
    # para PEDIR exame, e ver preço ali só criaria a dúvida de quanto
    # o paciente vai pagar — pergunta que a clínica não responde.
    #
    # `base.group_system` junto porque o administrador do sistema NÃO
    # está em `group_gestor`: ele tem os dados por ACL e não veria o
    # campo na tela. O verificador `--views` pegou.
    preco_particular = fields.Monetary(
        string="Preço rede particular",
        groups="gz_clinica.group_gestor,base.group_system",
        help="Referência do que o mercado cobra. Uso interno, para "
             "análise — não é cobrado nem aparece ao paciente.")
    preco_parceria_externa = fields.Monetary(
        string="Preço parceria externa",
        groups="gz_clinica.group_gestor,base.group_system",
        help="O que o laboratório parceiro cobra da Convsul.")
    preco_parceria_interna = fields.Monetary(
        string="Preço parceria interna",
        groups="gz_clinica.group_gestor,base.group_system",
        help="Referência do que custaria se executado internamente. "
             "Serve para decidir se vale trazer o exame para dentro.")
    currency_id = fields.Many2one(
        "res.currency", string="Moeda",
        default=lambda self: self.env.company.currency_id,
        groups="gz_clinica.group_gestor,base.group_system")

    observacao = fields.Char(
        string="Preparo / observação",
        help="Jejum, coleta, restrições. Aparece ao pedir.")
    active = fields.Boolean(default=True)

    #: **Unicidade pelo NOME, não pelo código.**
    #:
    #: Conferido na planilha real de 142 exames: os nomes são únicos,
    #: e os códigos repetem em treze linhas — oito sem código (`—`) e
    #: cinco pares legítimos como "TSH (DB)" e "TSH (Urgente)".
    #:
    #: Constraint por código recusaria a carga inicial inteira.
    #: **Constraint em Python, não SQL.**
    #:
    #: `unique(name, company_id)` NÃO impede duplicata quando
    #: `company_id` é vazio — no Postgres, `NULL` nunca é igual a
    #: `NULL`, e o índice único deixa passar quantas linhas quiser.
    #:
    #: E vazio é o caso NORMAL aqui: exame sem empresa vale para o
    #: grupo inteiro. A constraint existia e não protegia nada.
    #:
    #: Achado ao rodar a suíte em 31/08/2026 —
    #: `test_nome_duplicado_e_recusado` criava dois "Exame Único" e
    #: nenhum erro subia.
    @api.constrains("name", "company_id")
    def _check_nome_unico(self):
        for rec in self:
            dominio = [("id", "!=", rec.id), ("name", "=ilike", rec.name)]
            dominio.append(("company_id", "=", rec.company_id.id
                            if rec.company_id else False))
            if self.sudo().search_count(dominio):
                raise ValidationError(_(
                    "Já existe um exame chamado %s.\n\n"
                    "Nomes precisam ser únicos: é por eles que o "
                    "sistema identifica duplicata na importação."
                ) % rec.name)

    company_id = fields.Many2one(
        "res.company", string="Unidade",
        help="Vazio vale para todas.")

    @api.constrains("name")
    def _check_nome(self):
        for rec in self:
            if not (rec.name or "").strip():
                raise ValidationError(_("Informe o nome do exame."))

    # ------------------------------------------------------------------
    @api.model
    def gz_localizar(self, nome, codigo=None):
        """Acha pelo nome; o código é desempate.

        Nome primeiro porque é o que o médico digita e o que a planilha
        garante único. O código serve quando o nome mudou de grafia
        entre uma tabela e outra.
        """
        nome = (nome or "").strip()
        if not nome:
            return self.browse()
        achado = self.search([("name", "=ilike", nome)], limit=1)
        if achado or not codigo:
            return achado
        return self.search([("codigo", "=", str(codigo).strip())], limit=1)

    # ------------------------------------------------------------------
    def action_gz_baixar_modelo(self):
        """Planilha em branco para carga e atualização.

        Mesmo padrão do modelo de remessa: os nomes TÉCNICOS na linha 2
        são o que o import nativo do Odoo procura, e a aba de instruções
        explica cada coluna.

        Existe porque o import do Odoo aceita qualquer cabeçalho e falha
        em silêncio quando ele não bate — quem preenche adivinha, e a
        planilha é recusada sem dizer o que faltou.
        
        SEM `@api.model` (08/09/2026): botão de view SEMPRE manda os
        ids selecionados como primeiro argumento posicional. Método
        comum passa por `call_kw_multi`, que consome os ids; um
        `@api.model` passa por `call_kw_model`, que os repassa — e o
        método não os espera:

            TypeError: ...() takes 1 positional argument but 2 were
            given

        Achado por verificador escrito depois de o mesmo defeito
        derrubar um botão novo em produção. Este aqui esperava o
        clique havia tempo — `self` pode vir vazio e o método não lê
        registro nenhum dele, então a remoção do decorador basta.
        """
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
        except ImportError:
            raise UserError(_(
                "A biblioteca openpyxl não está disponível nesta "
                "instalação."))

        colunas = [
            ("name", "Nome do exame", True, "Hemograma completo",
             "Como aparece para quem pede. É por ele que o sistema "
             "identifica duplicata — nomes precisam ser únicos."),
            ("codigo", "Código", False, "HMG",
             "Código do laboratório. PODE repetir: 'TSH (DB)' e "
             "'TSH (Urgente)' compartilham o mesmo."),
            ("categoria", "Categoria", False, "laboratorial",
             "laboratorial, imagem ou outro. Vazio vale como "
             "laboratorial."),
            ("observacao", "Preparo / observação", False,
             "Jejum de 8 horas",
             "Aparece ao pedir o exame. Deixe vazio se não houver."),
            ("preco_particular", "Preço rede particular", False, "25,17",
             "REFERÊNCIA, uso interno. A clínica não vende exame — "
             "estes valores servem para análise de mercado e não "
             "aparecem ao médico nem ao paciente."),
            ("preco_parceria_externa", "Preço parceria externa", False,
             "15,00",
             "O que o laboratório parceiro cobra da Convsul."),
            ("preco_parceria_interna", "Preço parceria interna", False,
             "42,38",
             "Referência do que custaria executar internamente. Serve "
             "para decidir se vale trazer o exame para dentro."),
            ("active", "Ativo", False, "VERDADEIRO",
             "VERDADEIRO ou FALSO. Vazio vale como ativo. Use FALSO "
             "para tirar de circulação sem apagar o histórico."),
        ]

        livro = Workbook()
        aba = livro.active
        aba.title = "Exames"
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

        guia = livro.create_sheet("Instruções")
        for larg, letra in ((26, "A"), (14, "B"), (22, "C"), (78, "D")):
            guia.column_dimensions[letra].width = larg
        for col, titulo in enumerate(
                ["Coluna (nome técnico)", "Obrigatória", "Exemplo",
                 "O que é"], start=1):
            c = guia.cell(row=1, column=col, value=titulo)
            c.font = cabecalho
            c.fill = obrig
        for linha, (tecnico, rotulo, obrigatoria, exemplo, ajuda) in \
                enumerate(colunas, start=2):
            guia.cell(row=linha, column=1,
                      value="%s (%s)" % (rotulo, tecnico))
            guia.cell(row=linha, column=2,
                      value="sim" if obrigatoria else "não")
            guia.cell(row=linha, column=3, value=exemplo)
            cel = guia.cell(row=linha, column=4, value=ajuda)
            cel.alignment = Alignment(wrap_text=True, vertical="top")

        fim = len(colunas) + 3
        guia.cell(row=fim, column=1, value="Como importar").font = Font(
            bold=True)
        guia.cell(row=fim + 1, column=1, value=(
            "Use Favoritos → Importar registros na própria lista de "
            "exames. O Odoo lê os nomes técnicos da linha 2.\n\n"
            "Para ATUALIZAR em vez de criar, importe também a coluna "
            "'id' com o identificador externo — sem ela, cada "
            "importação cria registros novos e o nome duplicado é "
            "recusado."))
        guia.cell(row=fim + 1, column=1).alignment = Alignment(
            wrap_text=True, vertical="top")
        guia.merge_cells(start_row=fim + 1, start_column=1,
                         end_row=fim + 1, end_column=4)

        fluxo = io.BytesIO()
        livro.save(fluxo)
        anexo = self.env["ir.attachment"].create({
            "name": "modelo-catalogo-exames.xlsx",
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


class GzClinicaExame(models.Model):
    """O PEDIDO passa a escolher do catálogo."""

    _inherit = "gz.clinica.exame"

    catalogo_id = fields.Many2one(
        "gz.clinica.exame.catalogo", string="Exame",
        ondelete="restrict",
        help="Escolha da lista. O nome e o procedimento faturável vêm "
             "daqui.")

    @api.onchange("catalogo_id")
    def _onchange_catalogo(self):
        """Preenche o texto e o procedimento a partir do catálogo.

        **`tipo_exame` continua existindo e continua preenchido.** A
        base tem exames como texto há anos, e trocar o campo obrigaria
        migrar tudo de uma vez. Quem escolher do catálogo ganha o elo
        com a coparticipação; quem digitar continua funcionando.

        **Não copia procedimento.** O catálogo não tem mais esse elo:
        a clínica não executa nem cobra exame, e ligá-lo a um
        procedimento faturável convidava a cobrar pelo que ela não faz.
        """
        if not self.catalogo_id:
            return
        self.tipo_exame = self.catalogo_id.name
        if self.catalogo_id.categoria:
            self.categoria = self.catalogo_id.categoria

