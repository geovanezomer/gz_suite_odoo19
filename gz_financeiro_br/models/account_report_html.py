# -*- coding: utf-8 -*-
"""
Visualização em tela dos relatórios do base_accounting_kit.

Os wizards do kit só oferecem Imprimir (PDF) e Exportar XLSX. Não há como
conferir um relatório sem gerar arquivo — o que obriga a sair do Odoo para
uma coisa trivial.

A solução aproveita algo que o Odoo já faz: todo relatório QWeb é
**renderizado em HTML antes** de virar PDF. O que muda entre os dois é o
``report_type`` da ação devolvida (``qweb-pdf`` ou ``qweb-html``) — o
template, os dados e o cálculo são exatamente os mesmos.

Então basta chamar o mesmo método que o botão Imprimir chama e trocar o
``report_type`` no dicionário de retorno. Zero duplicação de lógica: se o
relatório mudar, a visualização muda junto.
"""
from odoo import _, api, models
from odoo.exceptions import UserError


def _para_html(action):
    """Converte uma ação de relatório PDF em visualização HTML.

    O DESVIO DO LAYOUT (12/09/2026)
    ===============================
    O `report_action` do Odoo NÃO devolve sempre uma ação de
    relatório. Se a empresa não tem `external_report_layout_id` e o
    usuário é administrador, ele devolve a tela de ESCOLHER LAYOUT:

        if self.env.is_admin() and not company.external_report_layout_id
                and config and not discard_logo_check:
            return self._action_configure_external_report_layout(...)

    Era isso que fazia o DRE dizer "não devolveu uma ação de
    impressão". Nada quebrado no relatório — a empresa só nunca
    escolheu o layout, e o Odoo tentava perguntar.

    O desvio é útil para IMPRIMIR, porque o PDF sai sem cabeçalho. Mas
    para VISUALIZAR em HTML ele atrapalha: a tela de layout aparece no
    lugar do relatório, e quem clicou em "Visualizar" não entende o
    que foi perguntado.

    `discard_logo_check` no contexto é a chave que o próprio Odoo
    oferece para pular a pergunta — ver a condição acima. O layout
    continua pendente para quem for imprimir; só não bloqueia a
    leitura.
    """
    if not isinstance(action, dict) or action.get('type') != 'ir.actions.report':
        # A mensagem nomeia O QUE veio (12/09/2026). A versão
        # anterior dizia só "não devolveu uma ação de impressão", e
        # quem a lesse procuraria defeito no relatório — quando a
        # causa era a empresa sem layout de documento configurado, e o
        # Odoo devolvendo a tela de escolha no lugar.
        recebido = (action.get('type') if isinstance(action, dict)
                    else type(action).__name__)
        raise UserError(_(
            "Este relatório não devolveu uma ação de impressão: veio "
            "'%(t)s'.\n\nSe for 'ir.actions.act_window', a empresa "
            "ainda não tem layout de documento escolhido — configure "
            "em Configurações → Empresas → Configurar layout do "
            "documento, ou imprima em PDF uma vez para o Odoo "
            "perguntar."
        ) % {'t': recebido or _('nada')})
    action = dict(action)
    if action.get('report_type') == 'qweb-pdf':
        action['report_type'] = 'qweb-html'
    # Sem isso o Odoo abre o diálogo de download em vez de renderizar.
    action['close_on_report_download'] = False

    return action




class GzReportFinancialHtml(models.AbstractModel):
    """Recalcula o DRE no servidor em vez de recebê-lo pela URL.

    HISTÓRICO DESTE DEFEITO (12 e 21/09/2026)
    =========================================
    O `view_report_pdf` põe o relatório INTEIRO calculado no `data`
    — `report_lines`, uma linha por conta, e `journal_items`. No PDF
    isso nunca incomodou: o download é POST.

    Na visualização HTML, o cliente monta a URL assim quando o `data`
    não é vazio:

        /report/html/<nome>?options=<data>&context=<contexto>

    1ª tentativa: nada feito → 414 Request-URI Too Large no nginx.
    2ª tentativa: mover o `data` para o CONTEXTO. Errado — o contexto
    TAMBÉM vai na URL. Os dados não chegavam íntegros, a renderização
    falhava, e o quadro do navegador recebia uma página de erro:
        TypeError: Cannot read properties of null
                   (reading 'querySelectorAll')

    O desenho certo é NÃO TRANSPORTAR. A tela manda só o id do
    assistente — alguns bytes — e aqui o relatório é recalculado pelo
    mesmo `view_report_pdf` de sempre. Nenhum número muda: é a mesma
    função, chamada no servidor em vez de no clique.
    """
    _inherit = 'report.base_accounting_kit.report_financial'

    @api.model
    def _get_report_values(self, docids, data=None):
        data = data or {}
        wizard_id = data.get('gz_wizard_id')
        if wizard_id and 'report_lines' not in data:
            wizard = self.env['financial.report'].browse(
                int(wizard_id)).exists()
            if not wizard:
                # O assistente é transitório: some na limpeza
                # periódica. Dizer isso é melhor que um erro genérico.
                raise UserError(_(
                    'O relatório expirou. Feche esta tela e gere o '
                    'relatório de novo.'))
            data = wizard.with_context(
                discard_logo_check=True).view_report_pdf().get('data')
        return super()._get_report_values(docids, data=data)


class AccountCommonReport(models.TransientModel):
    """Base dos relatórios de razão, balancete, diários e impostos.

    ATENÇÃO: account.common.report é TransientModel. Herdar com
    AbstractModel faz o Odoo recusar a carga do registro inteiro
    ("transforms the transient model into a non-transient model").
    """

    _inherit = 'account.common.report'

    def gz_action_visualizar(self):
        self.ensure_one()
        return _para_html(
            self.with_context(discard_logo_check=True).check_report())


class AccountReportXlsxMixin(models.AbstractModel):
    """Base dos livros caixa, banco e diário.

    Este, ao contrário do account.common.report, é AbstractModel de fato —
    o tipo da classe precisa bater exatamente com o do modelo original,
    senão o Odoo recusa carregar o registro.
    """

    _inherit = 'account.report.xlsx.mixin'

    def gz_action_visualizar(self):
        self.ensure_one()
        return _para_html(
            self.with_context(discard_logo_check=True).check_report())


class FinancialReport(models.TransientModel):
    """Balanço, DRE e fluxo de caixa usam view_report_pdf em vez de
    check_report."""

    _inherit = 'financial.report'

    def gz_action_visualizar(self):
        """Abre o DRE em tela sem mandar o relatório pela URL.

        O `data` vira só o id deste assistente; o servidor recalcula
        ao renderizar — ver `GzReportFinancialHtml`. É o que mantém a
        URL em alguns bytes, qualquer que seja o período.
        """
        self.ensure_one()
        action = self.with_context(
            discard_logo_check=True).view_report_pdf()
        if isinstance(action, dict):
            action = dict(action, data={'gz_wizard_id': self.id})
        return _para_html(action)


class AgedTrialBalance(models.TransientModel):
    """A antiguidade de saldos tem wizard próprio."""

    _inherit = 'account.aged.trial.balance'

    def gz_action_visualizar(self):
        self.ensure_one()
        return _para_html(
            self.with_context(discard_logo_check=True).check_report())
