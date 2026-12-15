# -*- coding: utf-8 -*-
"""FITID na linha do extrato: o campo que o Odoo 19 tirou.

O DEFEITO
=========
O `ofx_importar` gravava `unique_import_id` ao criar a linha e buscava
nesse campo para detectar duplicidade. **O campo não existe no Odoo 19**
— saiu junto com o importador nativo de extratos.

Consequência: ou o `create` levantava erro na primeira transação com
FITID, ou o Odoo descartava o campo em silêncio e a detecção de
duplicidade procurava numa coluna inexistente, sem nunca achar nada.

Ninguém viu porque a ferramenta não tinha tela e nunca foi chamada com
arquivo real. Foi o importador que se recomendava como "o certo" —
enquanto o de terceiros, que duplicava, era o único alcançável.

A CORREÇÃO
==========
Campo próprio, indexado, com unicidade por diário. O índice porque a
detecção de duplicidade faz `in` sobre centenas de FITIDs a cada
importação; a unicidade por diário porque o mesmo FITID pode existir em
contas diferentes — o Santander numera por conta, não globalmente.

O FITID entra como o banco manda, sem prefixo de diário. A composição
"journal-conta-fitid" que existia antes era gambiarra para conviver com
um campo global; com unicidade por diário, o FITID puro basta e continua
legível — dá para procurar no extrato do banco pelo mesmo número.

POR QUE NÃO `transaction_details`
=================================
O Odoo 19 tem um `transaction_details` do tipo JSON na linha. Guardar o
FITID ali seria "usar o nativo", mas JSON não indexa e não aceita
constraint de unicidade. A detecção de duplicidade — que é o motivo de
o campo existir — ficaria lenta e sem garantia.
"""
import logging

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountBankStatementLine(models.Model):
    _inherit = "account.bank.statement.line"

    gz_importacao_id = fields.Many2one(
        "gz.extrato.importado", string="Importação", readonly=True,
        index=True, ondelete="set null",
        help="O arquivo de onde esta linha veio. Permite desfazer a "
             "importação inteira em vez de apagar linha a linha.")

    gz_fitid = fields.Char(
        string="FITID",
        index=True,
        readonly=True,
        help="Identificador da transação no arquivo OFX, como o banco "
             "enviou. É o que impede importar o mesmo extrato duas "
             "vezes, e permite achar esta linha a partir do extrato do "
             "banco meses depois.",
    )

    # Unicidade por DIÁRIO, não global: bancos numeram por conta.
    # Nome sem underscore inicial nem "constraint" no fim, como o Odoo 19
    # pede para models.Constraint.
    _gz_fitid_unico_por_diario = models.Constraint(
        "unique(journal_id, gz_fitid)",
        "Esta transação já foi importada neste diário (mesmo FITID).",
    )

    # ------------------------------------------------------------------
    # Situação da linha, para a fila de conciliação
    # ------------------------------------------------------------------
    gz_fatura_id = fields.One2many(
        "account.move", "gz_origem_extrato_id",
        string="Fatura nascida desta linha", readonly=True)

    # Adiada: "não sei o que é isto ainda". Sai da fila sem sumir.
    # Bling e Conta Azul chamam de "Ignorar"; aqui o nome é mais
    # honesto — ignorar sugere esquecer, e a linha volta em 7 dias.
    gz_adiada_ate = fields.Date(
        string="Adiada até", readonly=True, index=True,
        help="Linha deixada para depois, com motivo no chatter. Volta "
             "à fila nesta data.")
    gz_adiada_motivo = fields.Char(string="Motivo do adiamento",
                                   readonly=True)

    gz_situacao = fields.Selection(
        [("pendente", "A conciliar"),
         ("adiada", "Adiada"),
         ("rascunho", "Fatura provisória"),
         ("conciliada", "Conciliada")],
        string="Situação", compute="_compute_gz_situacao", store=True,
        index=True,
        help="A conciliar: nada foi feito. Fatura provisória: existe "
             "uma fatura em rascunho ligada a esta linha, esperando "
             "confirmação. Conciliada: fechada com o banco.")

    # ------------------------------------------------------------------
    # A sugestão gravada — é o que a fila de conciliação lê
    # ------------------------------------------------------------------
    #
    # Calculada na IMPORTAÇÃO e por botão, nunca em compute ao abrir a
    # tela. O arbitrador varre títulos, parcelas, regras e três memórias;
    # quarenta linhas na fila seriam quarenta varreduras a cada
    # abertura. Gravada, a lista lê quatro campos.
    #
    # Vive no gz_financeiro_br e não no gz_mcp pelo mesmo motivo do
    # gz_fitid: o gz_mcp depende deste módulo, e o inverso é ciclo.
    gz_sugestao_acao = fields.Selection(
        [("titulo", "Casar com título"),
         ("confirmar_fatura", "Confirmar fatura em rascunho"),
         ("lancar_nota", "Lançar nota fiscal"),
         ("transferencia", "Transferência entre empresas"),
         ("conta", "Lançar em conta"),
         ("nenhuma", "Sem sugestão")],
        string="Sugestão", readonly=True, index=True)
    gz_sugestao_confianca = fields.Integer(
        string="Confiança", readonly=True, index=True,
        help="0 a 100. Acima de 90 pode ser aceito sem conferir; entre "
             "60 e 89 vale um olhar; abaixo, é palpite.")
    gz_sugestao_faixa = fields.Selection(
        [("verde", "Aceitar"), ("amarelo", "Conferir"), ("cinza", "Sem")],
        string="Faixa", compute="_compute_gz_sugestao_faixa", store=True,
        index=True)
    gz_sugestao_razao = fields.Char(string="Por quê", readonly=True)
    gz_sugestao_move_line_id = fields.Many2one(
        "account.move.line", string="Título sugerido", readonly=True)
    gz_sugestao_account_id = fields.Many2one(
        "account.account", string="Conta sugerida", readonly=True)
    gz_sugestao_partner_id = fields.Many2one(
        "res.partner", string="Parceiro sugerido", readonly=True)
    # Integer, não Many2one.
    #
    # `gz.nfe.recebida` vive no gz_mcp, que carrega DEPOIS deste módulo
    # (ele depende daqui). Um Many2one para modelo que ainda não existe
    # aborta a carga:
    #
    #   AssertionError: Field ... with unknown comodel_name
    #                   'gz.nfe.recebida'
    #
    # É a mesma armadilha do ciclo de dependência, por outro caminho.
    # Guardar o id resolve: quem precisa do registro faz `browse`, e o
    # gz_mcp já está carregado quando alguém lê.
    gz_sugestao_empresa_par_id = fields.Many2one(
        "res.company", string="Empresa da transferência", readonly=True,
        help="Na transferência entre empresas, a empresa citada no "
             "histórico do extrato.")
    gz_sugestao_move_id = fields.Many2one(
        "account.move", string="Fatura sugerida", readonly=True,
        help="Fatura em rascunho que casa com esta linha. Confirmá-la "
             "concilia automaticamente.")
    gz_sugestao_nfe_id = fields.Integer(
        string="Nota sugerida (id)", readonly=True,
        help="Id da gz.nfe.recebida sugerida. Integer e não Many2one "
             "porque o modelo vive no gz_mcp, que carrega depois deste.")
    gz_sugestao_linha_par_id = fields.Many2one(
        "account.bank.statement.line", string="Linha par", readonly=True,
        help="Na transferência entre empresas, a linha do outro lado.")
    gz_sugestao_em = fields.Datetime(string="Sugerido em", readonly=True)

    # ------------------------------------------------------------------
    # Como esta linha foi resolvida — o numerador do auto-match rate
    # ------------------------------------------------------------------
    #
    # A pergunta que este campo responde é a única que importa ao longo
    # dos meses: **isto está ficando melhor?**
    #
    # Sem ele o indicador não existe. Dá para contar quantas linhas
    # foram conciliadas, mas não COMO — e "80% conciliado" não diz nada
    # se metade foi digitada à mão.
    #
    # Gravado no momento da resolução, não computado depois: a
    # sugestão que existia naquele instante some quando alguém
    # recalcula, e o histórico precisa do que estava lá na hora.
    gz_resolucao = fields.Selection(
        [("aceita", "Aceita como sugerido"),
         ("lote", "Aceita em lote"),
         ("ajustada", "Sugestão ajustada"),
         ("manual", "Resolvida à mão"),
         ("regra_lote", "Aplicada a semelhantes")],
        string="Como foi resolvida", readonly=True, index=True)
    gz_resolucao_confianca = fields.Integer(
        string="Confiança na hora", readonly=True,
        help="O score que a sugestão tinha quando a linha foi "
             "resolvida. Guardado porque recalcular muda o score atual "
             "e apagaria a história.")
    gz_resolucao_em = fields.Datetime(string="Resolvida em", readonly=True,
                                      index=True)

    @api.model
    def _cron_gz_marcar_resolucoes(self, limite=500):
        """Rede de segurança do indicador, uma vez por dia.

        A auditoria encontrou QUINZE pontos que conciliam e sete
        marcados. Marcar em cada um é frágil por natureza: cada caminho
        novo nasce esquecido, e o indicador vai ficando torto sem
        ninguém perceber.

        POR QUE CRON E NÃO COMPUTE. A primeira versão fazia isto dentro
        de `_compute_gz_situacao`. Escrever num compute dispara
        recompute em cascata — e um `write` dentro de um compute que
        depende de campo escrito é receita de laço infinito. O cron faz
        o mesmo trabalho sem tocar no caminho da tela.

        Marca só o que ficou sem marca, e com o palpite CONSERVADOR: se
        estiver errado, alguém reverte, e reverter limpa.
        """
        pendentes = self.sudo().search([
            ("is_reconciled", "=", True),
            ("gz_resolucao", "=", False),
        ], limit=limite)
        for linha in pendentes:
            try:
                # Savepoint por linha: sem ele, a falha de uma desfaz as
                # marcas já feitas nas anteriores (26/09/2026).
                with self.env.cr.savepoint():
                    linha._gz_marcar_resolucao(linha._gz_resolucao_padrao())
            except Exception as exc:  # noqa: BLE001
                _logger.info("Resolução da linha %s não marcada: %s",
                             linha.id, str(exc)[:100])
        if pendentes:
            _logger.info(
                "GZ auto-match: %s linha(s) conciliadas sem marca "
                "receberam a classificação padrão. Se o número for "
                "alto, há caminho de conciliação sem marcação "
                "explícita.", len(pendentes))
        return True

    def _gz_resolucao_padrao(self):
        """Como classificar quando ninguém disse explicitamente.

        REDE DE SEGURANÇA. A marcação explícita nos caminhos conhecidos
        continua valendo e é mais precisa — ela sabe se houve ajuste.
        Isto pega o resto.
        
        A auditoria encontrou QUINZE pontos que conciliam e sete
        marcados. Marcar em cada ponto é frágil por natureza: cada
        caminho novo nasce esquecido, e o indicador vai ficando torto
        sem ninguém perceber. O default fecha o buraco.

        Sem sugestão na hora → "manual". Com sugestão → "aceita", que é
        o palpite conservador: se estava errado, alguém reverte, e o
        reverter limpa a marca.
        """
        self.ensure_one()
        if not self.gz_sugestao_acao or self.gz_sugestao_acao == "nenhuma":
            return "manual"
        return "aceita"

    def _gz_marcar_resolucao(self, como):
        """Registra COMO a linha foi resolvida, no instante em que foi."""
        for l in self:
            if l.gz_resolucao:
                continue   # já marcada: reverter e refazer não reconta
            l.sudo().write({
                "gz_resolucao": como,
                "gz_resolucao_confianca": l.gz_sugestao_confianca or 0,
                "gz_resolucao_em": fields.Datetime.now(),
            })
        return True

    # A assinatura da descrição, GRAVADA e indexada.
    #
    # "Linhas semelhantes" no wizard comparava a assinatura de até 200
    # linhas em Python a cada abertura — o mesmo N+1 que a sugestão
    # gravada evitou, reintroduzido no compute seguinte. Gravada aqui,
    # semelhante é `search([('gz_assinatura', '=', x)])`: uma consulta
    # indexada.
    gz_assinatura = fields.Char(
        string="Assinatura", compute="_compute_gz_assinatura", store=True,
        index=True,
        help="A parte estável do histórico, sem números e datas. Duas "
             "linhas com a mesma assinatura são 'a mesma coisa' para a "
             "memória de conciliação.")

    @api.depends("payment_ref")
    def _compute_gz_assinatura(self):
        Memoria = (self.env["gz.conciliacao.memoria"].sudo()
                   if "gz.conciliacao.memoria" in self.env else None)
        for l in self:
            if Memoria is None:
                l.gz_assinatura = False
            else:
                l.gz_assinatura = Memoria._gz_assinatura(l.payment_ref) or False

    @api.depends("gz_sugestao_confianca", "gz_sugestao_acao")
    def _compute_gz_sugestao_faixa(self):
        for l in self:
            if not l.gz_sugestao_acao or l.gz_sugestao_acao == "nenhuma":
                l.gz_sugestao_faixa = "cinza"
            elif l.gz_sugestao_confianca >= 90:
                l.gz_sugestao_faixa = "verde"
            elif l.gz_sugestao_confianca >= 60:
                l.gz_sugestao_faixa = "amarelo"
            else:
                l.gz_sugestao_faixa = "cinza"

    def gz_calcular_sugestao(self):
        """Roda o arbitrador e grava. Idempotente."""
        if "ai.tool" not in self.env:
            return False
        Arbitro = self.env["ai.tool"].sudo()
        if not hasattr(Arbitro, "_gz_arbitrar"):
            return False
        for linha in self.filtered(lambda l: not l.is_reconciled):
            try:
                r = Arbitro._gz_arbitrar(linha)
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Sugestão da linha %s falhou: %s",
                                linha.id, str(exc)[:120])
                r = {"acao": "nenhuma", "confianca": 0,
                     "razao": str(exc)[:200]}
            linha.sudo().write({
                "gz_sugestao_acao": r.get("acao") or "nenhuma",
                "gz_sugestao_confianca": int(r.get("confianca") or 0),
                "gz_sugestao_razao": (r.get("razao") or "")[:500],
                "gz_sugestao_move_line_id": r.get("move_line_id") or False,
                "gz_sugestao_account_id": r.get("account_id") or False,
                "gz_sugestao_partner_id": r.get("partner_id") or False,
                # Integer: 0 e não False, para o campo não guardar um
                # booleano onde se espera id.
                "gz_sugestao_empresa_par_id": r.get("empresa_par_id") or False,
                "gz_sugestao_move_id": r.get("move_id") or False,
                "gz_sugestao_nfe_id": r.get("nfe_recebida_id") or 0,
                "gz_sugestao_linha_par_id": r.get("linha_par_id") or False,
                "gz_sugestao_em": fields.Datetime.now(),
            })
        return True

    def action_gz_recalcular_sugestao(self):
        self.gz_calcular_sugestao()
        return True

    gz_contraparte = fields.Char(
        string="Contraparte", compute="_compute_gz_contraparte",
        store=True,
        help="Quem está do outro lado: o parceiro da linha, ou o da "
             "fatura ligada a ela, ou o nome que veio no histórico do "
             "banco.")

    @api.depends("is_reconciled", "gz_fatura_id.state", "gz_adiada_ate")
    def _compute_gz_situacao(self):
        hoje = fields.Date.context_today(self)
        for linha in self:
            if linha.is_reconciled:
                linha.gz_situacao = "conciliada"

            elif linha.gz_fatura_id.filtered(lambda m: m.state == "draft"):
                linha.gz_situacao = "rascunho"
            elif linha.gz_adiada_ate and linha.gz_adiada_ate > hoje:
                linha.gz_situacao = "adiada"
            else:
                linha.gz_situacao = "pendente"

    @api.model
    def _cron_gz_reabrir_adiadas(self):
        """B15 (09/10/2026): a linha adiada volta à fila no dia marcado.

        `gz_situacao` é armazenada e depende de HOJE; nada a recalculava
        quando o prazo vencia, e a linha ficava "adiada" para sempre.
        Esta rotina diária recalcula só as vencidas."""
        hoje = fields.Date.context_today(self)
        vencidas = self.sudo().search([
            ("gz_situacao", "=", "adiada"), ("gz_adiada_ate", "<=", hoje)])
        if vencidas:
            self.env.add_to_compute(self._fields["gz_situacao"], vencidas)
            vencidas.flush_recordset(["gz_situacao"])
        return len(vencidas)

    @api.depends("partner_id", "gz_fatura_id.partner_id", "payment_ref")
    def _compute_gz_contraparte(self):
        """Do mais confiável ao menos: parceiro da linha, parceiro da
        fatura, texto do banco."""
        for linha in self:
            if linha.partner_id:
                linha.gz_contraparte = linha.partner_id.name
            elif linha.gz_fatura_id and linha.gz_fatura_id[0].partner_id:
                linha.gz_contraparte = linha.gz_fatura_id[0].partner_id.name
            else:
                # "PAGAMENTO DE BOLETO OUTROS BANCOS  DENTAL BRASIL":
                # o nome vem depois de dois espaços na maioria dos
                # bancos. Tenta isso; senão, o histórico inteiro.
                ref = (linha.payment_ref or "").strip()
                partes = [p for p in ref.split("  ") if p.strip()]
                linha.gz_contraparte = (partes[-1] if len(partes) > 1
                                        else ref)[:60]

    # ------------------------------------------------------------------
    # Cash Coding — a grade de classificação em massa
    # ------------------------------------------------------------------
    #
    # Campos de INTENÇÃO, não de resultado. A linha do extrato já está
    # postada; mudar a conta nela exigiria despostar. Aqui se guarda o
    # que o operador quer, e o botão aplica — mesmo desenho da sugestão
    # gravada, que já provou funcionar.
    #
    # E dá desfazer: enquanto não aplicou, é rascunho.
    #
    # A grade é uma VISÃO ALTERNATIVA das mesmas linhas, não uma fila
    # separada. A linha continua em "Conciliar Extratos" e pode ser
    # resolvida lá — quem prefere o wizard não perde nada.
    gz_cc_account_id = fields.Many2one(
        "account.account", string="Classificar em",
        # `check_company` evita o erro silencioso de escolher conta de
        # OUTRA empresa: com cinco no mesmo plano, o autocomplete
        # oferece todas, e o lançamento sairia na empresa errada.
        check_company=True,
        help="A conta onde esta linha será lançada. Enquanto não "
             "clicar em 'Lançar as classificadas', nada acontece.")
    gz_cc_analytic_id = fields.Many2one(
        "account.analytic.account", string="Conta analítica",
        check_company=True,
        help="Centro de custo. OPCIONAL — preencha quando fizer "
             "sentido separar (despesa pessoal do sócio, uma unidade "
             "específica), deixe vazio quando não.")
    gz_cc_partner_id = fields.Many2one(
        "res.partner", string="Contraparte a gravar",
        help="Só seleciona quem já existe. Criar cadastro na pressa da "
             "grade produz parceiro pobre que ninguém volta para "
             "completar — o cron de fornecedores cuida disso.")

    def action_gz_cc_preencher_da_sugestao(self):
        """Traz a conta que o arbitrador sugeriu para o campo editável.

        É a diferença entre trinta digitações e três correções. Só
        preenche o que está vazio — não sobrescreve o que o operador já
        digitou.
        """
        for l in self:
            if not l.gz_cc_account_id and l.gz_sugestao_account_id:
                l.gz_cc_account_id = l.gz_sugestao_account_id.id
            if not l.gz_cc_partner_id:
                l.gz_cc_partner_id = (
                    l.partner_id.id or l.gz_sugestao_partner_id.id or False)
        return True

    def action_gz_cc_lancar(self):
        """Lança as linhas classificadas. Uma por savepoint.

        Savepoint por linha porque uma falha no meio não pode desfazer
        as outras: o operador preencheu trinta, e perder as vinte e nove
        que deram certo por causa de uma é o tipo de coisa que faz
        alguém voltar para a planilha.
        """
        if "ai.tool" not in self.env:
            raise UserError(self.env._(
                "A classificação em massa depende do módulo gz_mcp."))
        Ferramenta = self.env["ai.tool"].sudo()

        alvo = self.filtered(
            lambda l: l.gz_cc_account_id and not l.is_reconciled)
        if not alvo:
            raise UserError(self.env._(
                "Nenhuma linha classificada.\n\n"
                "Preencha a coluna 'Classificar em' nas linhas que "
                "quiser lançar."))


        # Período fechado, ANTES de tentar trinta vezes.
        #
        # O Odoo recusa no post, mas o erro vem cru e uma vez por linha
        # — o operador veria trinta mensagens técnicas sem perceber que
        # a causa é a mesma. Conferir antes e dizer em português é a
        # diferença entre "não funcionou" e "o mês está fechado".
        #
        # Usa `_gz_bloqueios` do account_move_limpar, e não
        # `fiscalyear_lock_date` direto: aquele método já aprendeu que
        # olhar um campo só deixa passar QUATRO outros bloqueios —
        # venda, compra, imposto e o hard lock. Está documentado lá, e
        # eu quase repeti o erro.
        #
        # A chamada é por `move_id` e não por `self`: o método vive em
        # account.move, e chamar pela linha daria AttributeError.
        travadas = alvo.browse()
        for linha in alvo:
            if not linha.move_id or not hasattr(
                    linha.move_id, "_gz_bloqueios"):
                break
            if linha.move_id._gz_bloqueios(linha.move_id):
                travadas |= linha
        if travadas:
            raise UserError(self.env._(
                "%(n)s linha(s) são de período já FECHADO.\n\n"
                "Lançar ali mudaria um resultado que já foi apurado. "
                "Ou desmarque essas linhas, ou ajuste as datas de "
                "bloqueio em Financeiro → Datas de Bloqueio."
            ) % {"n": len(travadas)})
        feitas, falhas = 0, []
        for linha in alvo:
            try:
                with self.env.cr.savepoint():
                    suspensa = Ferramenta._gz_linha_suspensa(linha)
                    if not suspensa:
                        falhas.append((linha, self.env._(
                            "linha transitória não encontrada")))
                        continue
                    item = {
                        "account_id": linha.gz_cc_account_id.id,
                        "conta": linha.gz_cc_account_id.code or "",
                        "descricao": linha.payment_ref or "",
                        "valor": abs(float(linha.amount)),
                    }
                    if linha.gz_cc_analytic_id:
                        # `analytic_distribution` é um dicionário
                        # {id_da_conta: percentual}. Uma conta só = 100%.
                        item["analytic_distribution"] = {
                            str(linha.gz_cc_analytic_id.id): 100.0}
                    parceiro = (linha.gz_cc_partner_id.id
                                or linha.partner_id.id or False)
                    Ferramenta._gz_reclassificar(
                        linha, suspensa, [item], parceiro)
                    Ferramenta._gz_aprender_conta(linha, [item])
                    # Ajustada quando o operador MUDOU o que o sistema
                    # propôs; manual quando não havia proposta. A
                    # distinção importa: ajuste é sinal de que a
                    # sugestão existe mas erra; manual é sinal de que
                    # ela não existe.
                    linha._gz_marcar_resolucao(
                        "ajustada"
                        if linha.gz_sugestao_account_id
                        and linha.gz_sugestao_account_id != linha.gz_cc_account_id
                        else ("aceita" if linha.gz_sugestao_account_id
                              else "manual"))
                    # Limpa a intenção depois de aplicada. Sem isto a
                    # linha some da grade (fica conciliada) mas os
                    # campos ficam preenchidos — e se alguém reverter a
                    # conciliação, ela volta parecendo já classificada,
                    # com a chance de ser lançada duas vezes.
                    linha.write({
                        "gz_cc_account_id": False,
                        "gz_cc_analytic_id": False,
                        "gz_cc_partner_id": False,
                    })
                    feitas += 1
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Cash coding: linha %s falhou: %s",
                                linha.id, str(exc)[:150])
                falhas.append((linha, str(exc)[:80]))

        mensagem = self.env._("%s linha(s) lançada(s).") % feitas
        if falhas:
            mensagem += self.env._("\n\n%s não puderam:\n%s") % (
                len(falhas),
                "\n".join("· %s: %s" % ((l.payment_ref or "")[:32], m)
                           for l, m in falhas[:5]))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Classificação em massa"),
                "message": mensagem,
                "type": "success" if not falhas else "warning",
                "sticky": bool(falhas),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    # ------------------------------------------------------------------
    # Aceitar — o botão verde da fila
    # ------------------------------------------------------------------
    def action_gz_aceitar_sugestao(self):
        """Aplica a sugestão gravada, sem abrir wizard.

        É o "OK" do Xero e o "CONCILIAR" do Bling: quando o sistema tem
        certeza, um clique. Para o que não tem certeza — amarelo ou sem
        sugestão — abre o wizard, que é onde o operador decide.

        Cada ação vai pelo caminho que já existe. Nada de lógica nova
        aqui: este método só despacha.
        """
        self.ensure_one()
        if self.is_reconciled:
            return False
        acao = self.gz_sugestao_acao

        # Transferência ANTES da verificação de faixa.
        #
        # Ela quase nunca é verde — 95 quando o par foi encontrado, 80
        # quando não. Com a checagem de faixa primeiro, o botão
        # "Transferir" caía no wizard intermediário de conciliação, e o
        # operador tinha de achar o link lá dentro para chegar onde já
        # queria estar.
        #
        # O que importa aqui não é a confiança, é a NATUREZA: se o
        # dinheiro mudou de conta entre empresas do grupo, o caminho é
        # um só, com ou sem o par importado.
        if acao == "transferencia":
            return self._gz_abrir_transferencia()

        if self.gz_sugestao_faixa != "verde":
            return self._gz_abrir_wizard()

        Ferramenta = self.env["ai.tool"].sudo()

        if acao == "titulo" and self.gz_sugestao_move_line_id:
            titulo = self.gz_sugestao_move_line_id
            if titulo.reconciled:
                return self._gz_abrir_wizard()
            suspensa = Ferramenta._gz_linha_suspensa(self)
            if not suspensa:
                return self._gz_abrir_wizard()
            Ferramenta._gz_aplicar_conciliacao(
                self, suspensa, titulo, titulo.account_id)
            self._gz_marcar_resolucao("aceita")
            self.message_post(body=self.env._(
                "Conciliada com um clique contra <b>%s</b> — sugestão "
                "com %s%% de confiança.") % (
                    titulo.move_id.name, self.gz_sugestao_confianca))

        elif acao == "conta" and self.gz_sugestao_account_id:
            suspensa = Ferramenta._gz_linha_suspensa(self)
            if not suspensa:
                return self._gz_abrir_wizard()
            rateio = [{
                "account_id": self.gz_sugestao_account_id.id,
                "conta": self.gz_sugestao_account_id.code or "",
                "descricao": self.payment_ref or "",
                "valor": abs(float(self.amount)),
            }]
            parceiro = (self.partner_id.id or self.gz_sugestao_partner_id.id
                        or False)
            Ferramenta._gz_reclassificar(self, suspensa, rateio, parceiro)
            Ferramenta._gz_aprender_conta(self, rateio)
            self._gz_marcar_resolucao("aceita")
            # A razão da sugestão cita a descrição do extrato, que
            # vem do banco (09/09/2026).
            self.message_post(body=Markup(self.env._(
                "Lançada com um clique em <b>%s</b> — %s")) % (
                    self.gz_sugestao_account_id.display_name,
                    self.gz_sugestao_razao or ""))

        elif acao == "confirmar_fatura" and self.gz_sugestao_move_id:
            # Abre a fatura em rascunho para CONFERÊNCIA.
            #
            # Não posta sozinho, mesmo em verde: nota de fornecedor traz
            # imposto, vencimento e rateio, e postar em lote seria errar
            # em lote. Ao confirmar, o `action_post` concilia com esta
            # linha — o vínculo `gz_origem_extrato_id` cuida disso.
            fatura = self.gz_sugestao_move_id
            if not fatura.gz_origem_extrato_id:
                fatura.sudo().gz_origem_extrato_id = self.id
            return {
                "type": "ir.actions.act_window",
                "res_model": "account.move",
                "res_id": fatura.id,
                "view_mode": "form",
                "target": "current",
            }

        else:
            # lancar_nota e transferencia têm efeitos em outros
            # registros — nota vira fatura, transferência lança dois
            # lados. Merecem o wizard, mesmo em verde.
            return self._gz_abrir_wizard()

        self.invalidate_recordset(["is_reconciled"])
        return True

    def action_gz_aceitar_todas_verdes(self):
        """O CONCILIAR TODOS do Bling: tudo que está verde, de uma vez.

        Só título e conta — os dois caminhos que não abrem tela. Nota e
        transferência ficam para o clique individual.
        """
        # Botão de cabeçalho: com seleção, age nos selecionados; sem
        # seleção, age em TODAS as verdes pendentes da tela. É o que o
        # operador espera de "Aceitar todas" — e o que evita o clique
        # que não faz nada porque ninguém marcou checkbox.
        alvo = self
        if not alvo:
            dominio = self.env.context.get("active_domain") or []
            alvo = self.search(dominio + [("is_reconciled", "=", False)])
        verdes = alvo.filtered(
            lambda l: not l.is_reconciled
            and l.gz_sugestao_faixa == "verde"
            # `confirmar_fatura` fica de fora: abre tela, não pode ir
            # em lote. E é assim de propósito — a conferência é o
            # ponto em que o humano entra na esteira.
            and l.gz_sugestao_acao in ("titulo", "conta"))
        feitas, falhas = 0, []
        for linha in verdes:
            try:
                with self.env.cr.savepoint():
                    if linha.action_gz_aceitar_sugestao() is True:
                        # Sobrescreve o "aceita" que o método individual
                        # gravou: em lote é outra coisa, e a diferença
                        # importa — aceitar trinta de uma vez sem olhar
                        # não é o mesmo que aceitar uma conferindo.
                        linha.sudo().gz_resolucao = "lote"
                        feitas += 1
                    else:
                        falhas.append(linha.payment_ref or str(linha.id))
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Aceitar verde %s falhou: %s", linha.id, exc)
                falhas.append(linha.payment_ref or str(linha.id))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("Conciliação em lote"),
                "message": self.env._(
                    "%(ok)s conciliada(s) com um clique.%(f)s") % {
                        "ok": feitas,
                        "f": (self.env._(" %s não puderam: %s") % (
                            len(falhas), ", ".join(falhas[:3])))
                        if falhas else ""},
                "type": "success" if not falhas else "warning",
                "sticky": bool(falhas),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _gz_abrir_transferencia(self):
        """O assistente de transferência, com o que a linha já sabe."""
        self.ensure_one()
        contexto = {
            "default_valor": abs(self.amount),
            "default_data": self.date,
            "default_observacao": self.payment_ref or "",
            "gz_linha_extrato_id": self.id,
        }
        # Quem LANÇA a transferência é quem enviou. Saída: este diário é
        # a origem. Entrada: este é o DESTINO, e a origem fica em branco
        # — supor qual das outras quatro empresas mandou seria chute.
        if self.amount < 0:
            contexto["default_journal_origem_id"] = self.journal_id.id
        else:
            contexto["default_journal_destino_id"] = self.journal_id.id
        # A empresa citada no histórico, que o arbitrador já
        # identificou e gravou. Sem isto o operador escolhe de novo o
        # que o sistema acabou de dizer na sugestão — e sem ela o botão
        # Confirmar nem aparece, porque no modo "grupo" ele exige a
        # empresa de destino.
        if self.gz_sugestao_empresa_par_id:
            contexto["default_empresa_destino_id"] = \
                self.gz_sugestao_empresa_par_id.id
            contexto["default_modo"] = "grupo"
        elif self.gz_sugestao_linha_par_id:
            contexto["default_modo"] = "grupo"
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Transferência entre empresas"),
            "res_model": "gz.transferencia",
            "view_mode": "form",
            "target": "new",
            "context": contexto,
        }

    def _gz_abrir_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.conciliar.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_line_id": self.id},
        }

    # ------------------------------------------------------------------
    # Reverter — errar tem que ser barato
    # ------------------------------------------------------------------
    def action_gz_reverter(self):
        """Desfaz a conciliação e devolve a linha à fila. Um clique.

        No Odoo nativo isto exige quatro passos — abrir o lançamento,
        desconciliar, achar a linha, voltar. Ninguém faz, e o erro fica.
        Xero e Bling têm o botão; Conta Azul chama de "Desvincular".

        O que acontece por baixo depende do que foi feito:
          * casou com título → desconcilia; o título volta a aberto
          * lançou em conta → estorna o lançamento de contrapartida
          * criou fatura → a fatura fica; o vínculo é desfeito e ela
            volta a "não paga" — apagar documento é decisão de quem
            olha, não de um botão
        """
        self.ensure_one()
        if not self.is_reconciled:
            return False
        if "ai.tool" not in self.env:
            raise UserError(self.env._(
                "Reverter depende do módulo gz_mcp."))

        Ferramenta = self.env["ai.tool"].sudo()
        linhas = self.move_id.line_ids
        # Tudo que está reconciliado com as linhas deste extrato
        parciais = (linhas.mapped("matched_debit_ids")
                    | linhas.mapped("matched_credit_ids"))
        contrapartes = (parciais.mapped("debit_move_id")
                        | parciais.mapped("credit_move_id")) - linhas

        linhas.filtered("reconciled").remove_move_reconcile()

        # Contrapartida criada pela reclassificação (lançamento em
        # conta): estorna, porque foi o sistema quem criou
        for cp in contrapartes:
            mv = cp.move_id
            # Só o que o SISTEMA criou a partir desta linha: o vínculo
            # gz_origem_extrato_id diz isso. Fatura ou lançamento manual
            # conciliado contra a linha não tem o vínculo e fica — apagar
            # documento é decisão de quem olha, não de um botão.
            if (mv.move_type == "entry" and mv.state == "posted"
                    and mv.gz_origem_extrato_id == self):
                try:
                    Ferramenta._gz_documento_desfazer({"move_id": mv.id})
                except Exception as exc:  # noqa: BLE001
                    _logger.warning("Reverter %s: estorno de %s falhou: %s",
                                    self.id, mv.name, exc)

        self.invalidate_recordset(["is_reconciled"])
        if self.is_reconciled:
            # B21 (09/10/2026): a classificação em conta agora fica DENTRO
            # do lançamento do extrato (sem contrapartida em Diversos).
            # Desfazer é devolver a linha transitória — o caminho nativo.
            self.action_undo_reconciliation()
            self.invalidate_recordset(["is_reconciled"])

        # Limpa a marca de resolução.
        #
        # Sem isto o indicador MENTE ao contrário: a linha foi
        # revertida — ou seja, a conciliação estava errada — mas
        # continuaria contada como "aceita", acerto do motor. E como
        # `_gz_marcar_resolucao` recusa remarcar, a segunda tentativa
        # nunca seria registrada.
        #
        # O auto-match rate existe para acusar quando o motor piora.
        # Reverter é o sinal mais claro de que ele errou, e era
        # justamente o caso em que o número subia.
        self.sudo().write({
            "gz_resolucao": False,
            "gz_resolucao_confianca": 0,
            "gz_resolucao_em": False,
        })

        self.message_post(body=self.env._(
            "Conciliação <b>revertida</b> por %s. A linha voltou à "
            "fila.") % self.env.user.name)
        # A sugestão anterior continua válida — não recalcula
        return True

    # ------------------------------------------------------------------
    # Adiar — "não sei o que é isto ainda"
    # ------------------------------------------------------------------
    def action_gz_adiar(self):
        """Abre o wizard de adiamento."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.adiar.linha.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_line_id": self.id},
        }

    # ------------------------------------------------------------------
    # Conciliar contra um pagamento já registrado
    # ------------------------------------------------------------------
    def gz_conciliar_com_pagamento(self, payment):
        """Casa esta linha com um `account.payment` postado.

        Transferência, adiantamento e baixa de título criam um
        pagamento que debita ou credita a conta TRANSITÓRIA — a mesma
        que a linha do extrato usa. Casar os dois é conciliar a linha
        de "outstanding" do pagamento com a de "suspense" do extrato.

        É o que o `action_post` da fatura faz com o recebível; aqui é
        com o pagamento. Um lugar só para os três caminhos da Fase 3.
        """
        self.ensure_one()
        if self.is_reconciled or not payment or not payment.move_id:
            return False
        if payment.move_id.state != "posted":
            return False

        # A linha do pagamento na transitória — a que NÃO é o banco e
        # NÃO é o parceiro. `asset_current` sozinho pegaria também
        # "Cheques a compensar" e "Adiantamentos", que são ativo
        # circulante e podem estar no mesmo lançamento.
        def transitoria(move, diario):
            return move.line_ids.filtered(
                lambda l: not l.reconciled
                and l.account_id != diario.default_account_id
                and l.account_id.account_type not in (
                    "asset_receivable", "liability_payable")
                and (l.account_id == diario.suspense_account_id
                     or l.account_id in (
                         diario.outbound_payment_method_line_ids
                         | diario.inbound_payment_method_line_ids
                     ).mapped("payment_account_id")
                     or l.account_id == self.env.company
                     .account_journal_payment_debit_account_id
                     or l.account_id == self.env.company
                     .account_journal_payment_credit_account_id))
        pag_linhas = transitoria(payment.move_id, payment.journal_id)
        minhas = transitoria(self.move_id, self.journal_id)
        if not pag_linhas or not minhas:
            return False

        # Valores precisam bater em módulo
        if self.currency_id.compare_amounts(
                abs(sum(pag_linhas.mapped("balance"))),
                abs(sum(minhas.mapped("balance")))):
            return False

        # A suspensa do extrato e a outstanding do pagamento costumam
        # ser contas DIFERENTES. O `_gz_aplicar_conciliacao` já resolve
        # isso — reclassifica a linha do extrato para a conta do
        # título e concilia. Reaproveitar em vez de fazer button_draft
        # aqui, que travaria em período fechado.
        if "ai.tool" in self.env:
            Ferramenta = self.env["ai.tool"].sudo()
            suspensa = Ferramenta._gz_linha_suspensa(self)
            if suspensa:
                Ferramenta._gz_aplicar_conciliacao(
                    self, suspensa, pag_linhas, pag_linhas[0].account_id)
            else:
                return False
        else:
            (pag_linhas | minhas).reconcile()
        self.invalidate_recordset(["is_reconciled"])
        # Adiantamento e transferência interna passam por aqui, e
        # ficavam de fora do indicador. Terceiro caminho encontrado com
        # o mesmo esquecimento — o que sugere que marcar em cada ponto
        # de conciliação é frágil por natureza.
        self._gz_marcar_resolucao("aceita")
        self.message_post(body=self.env._(
            "Conciliada com o pagamento <b>%s</b>.") % payment.name)
        return True
