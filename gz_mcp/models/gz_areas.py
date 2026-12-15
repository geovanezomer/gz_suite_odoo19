# -*- coding: utf-8 -*-
"""Allow-list de modelos por área funcional, e liberação em massa.

Separado do ``ai_tool_core`` porque é configuração, não comportamento:
``GZ_AREAS`` muda quando um módulo novo entra na base, ``GZ_NEVER_WRITE``
quando uma decisão de segurança muda. Nenhuma das duas tem relação com o
dispatch de ferramentas, que ficou lá.

**``GZ_AREAS`` é código, não configuração de tela.** Modelo ausente desta
lista jamais recebe regra, por mais que se clique nos botões de
liberação — foi assim que ``account.report`` e ``account.move.reversal``
apareceram como "bloqueados pelo gateway" sem que ninguém tivesse
decidido bloqueá-los. Acrescentar exige alterar este arquivo e atualizar
o módulo.
"""
import logging

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AiToolAccess(models.Model):
    """Liberação de permissões em massa, por área funcional do Odoo."""

    _inherit = 'ai.tool.access'

    # Modelos agrupados por área. Só são criados os que existirem na base —
    # apps não instalados são ignorados silenciosamente.
    GZ_AREAS = {
        'financeiro': [
            'account.move', 'account.move.line', 'account.journal',
            'account.account', 'account.account.tag', 'account.group',
            'account.payment', 'account.payment.term', 'account.payment.term.line',
            'account.payment.method', 'account.payment.method.line',
            'account.bank.statement', 'account.bank.statement.line',
            'account.reconcile.model',
            'account.reconcile.model.line',
            'account.full.reconcile', 'account.partial.reconcile',
            'account.tax', 'account.tax.group', 'account.tax.repartition.line',
            'account.fiscal.position', 'account.fiscal.position.tax',
            'account.fiscal.position.account', 'account.incoterms',
            'account.analytic.account', 'account.analytic.plan',
            'account.analytic.line', 'account.analytic.applicability',
            'account.analytic.distribution.model',
            'res.partner.bank', 'res.bank',
            'res.currency', 'res.currency.rate',
            # Modelos deste portfólio que as ferramentas MCP consultam.
            #
            # Estavam FALTANDO até 08/08/2026, e o efeito era invisível em
            # produção: as ferramentas simplesmente recusavam com "AI tools
            # are not allowed to read...", e quem tivesse liberado as áreas
            # antes de eles existirem nunca ganhava acesso — a liberação em
            # massa só cria o que está nesta lista.
            #
            # Descoberto ao rodar a suíte pela primeira vez: 32 dos 79 erros
            # vinham daqui.
            'gz.nfe.recebida', 'gz.conciliacao.memoria',
            'gz.conta.memoria', 'gz.analitica.memoria',
            # 08/09/2026: o mapa código de serviço -> conta estava
            # fora da allow-list. É CONFIGURAÇÃO (qual conta usar para
            # cada código da lista de serviços), não dado sensível, e
            # sem ele não dá para semear a classificação de fora —
            # obrigando a lançar tudo e corrigir depois, uma a uma.
            'gz.codigo.servico.conta',
            # Holerite importado: o assistente precisa LER para a
            # dupla conferência. Só leitura — a área rh_cadastro é
            # gravável, mas o holerite vem da contabilidade e não se
            # edita a mão; corrigir aqui esconderia a divergência em
            # vez de resolvê-la.
            'gz.holerite.importado', 'gz.holerite.rubrica',
            'gz.conciliacao.decisao',
            'gz.fechamento.mes', 'gz.prestacao.contas',
            'gz.prestacao.contas.emissao',
            'gz.alerta', 'gz.alerta.evento', 'gz.alerta.destinatario',
            # Do Accounting Kit, consultados por cobranca_situacao,
            # contratos_listar e contrato_previa. Ignorados em silêncio se
            # o kit não estiver instalado — é o que o _gz_criar_acessos faz
            # com modelo inexistente.
            'account.followup', 'followup.line',
            'account.recurring.invoice', 'account.recurring.invoice.line',
            'gz.contrato.reajuste',

            # ----------------------------------------------------------
            # Wizards nativos do account.
            #
            # Faltavam, e o efeito era o mesmo bug de sempre: a sondagem
            # recebia "AI tools are not allowed to read" e concluía que a
            # funcionalidade não existia. Ela existe — o modelo é que não
            # estava nesta lista. Note que `move_estornar` já usava
            # `account.move.reversal` sem passar pelo gate (chama
            # `self.env[...]` direto), então a ferramenta dedicada
            # funcionava enquanto o acesso genérico ao mesmo modelo era
            # recusado. Incoerência que só aparece quando alguém sonda.
            'account.payment.register',
            'account.move.reversal',
            'account.move.send',
            'account.automatic.entry.wizard',
            'account.resequence.wizard',
            'account.merge.wizard',

            # ----------------------------------------------------------
            # Estrutura de relatório nativa.
            #
            # O modelo existe no `account` desde a v17, mas o motor de
            # cálculo (_get_lines, options, handlers) é do `account_reports`,
            # que é Enterprise e NÃO está nesta base. Liberar aqui devolve a
            # *definição* do relatório, não os números — é útil para
            # inspeção, e enganoso se for confundido com fonte de dados.
            # O balancete de verdade sai do base_accounting_kit, abaixo.
            'account.report', 'account.report.line',
            'account.report.column', 'account.report.expression',
            'account.report.external.value',

            # ----------------------------------------------------------
            # base_accounting_kit — relatórios contábeis.
            # É daqui que saem balancete, DRE, balanço, razão, aging e DFC.
            # Os AbstractModel `report.base_accounting_kit.*` devolvem dict
            # Python em `_get_report_values`, então o JSON sai sem passar
            # por PDF.
            'account.balance.report',
            'account.financial.report', 'financial.report',
            'account.report.general.ledger', 'account.report.partner.ledger',
            'account.aged.trial.balance',
            'cash.flow.report',
            'account.print.journal',
            'kit.account.tax.report',
            'account.common.report', 'account.common.account.report',
            'account.common.partner.report', 'account.common.journal.report',
            'account.day.book.report', 'account.bank.book.report',
            'account.cash.book.report',

            # ----------------------------------------------------------
            # base_accounting_kit — ativo imobilizado.
            # O nome é `account.asset.asset`; `account.asset` (sem repetir) é
            # o modelo Enterprise e não existe aqui. Sondar pelo nome errado
            # devolve "Model not found" e produz a conclusão errada de que
            # não há gestão de ativo nesta base.
            'account.asset.asset', 'account.asset.category',
            'account.asset.depreciation.line',
            'asset.depreciation.confirmation', 'asset.modify',
            'asset.dispose', 'asset.revaluation',

            # ----------------------------------------------------------
            # base_accounting_kit — operacional.
            #
            # `account.lock.date` é o caminho suportado para as datas de
            # bloqueio: o wizard confere `account.group_account_manager` e só
            # então escreve com sudo() na empresa. Resolve o fechamento de
            # período sem abrir escrita genérica em `res.company`, que
            # continua (e deve continuar) em GZ_NEVER_WRITE.
            'account.lock.date',
            'account.bulk.payment',
            'account.recurring.payments', 'account.recurring.entries.line',
            'account.fx.revaluation',
            'import.bank.statement',
            'multiple.invoice', 'multiple.invoice.layout',

            # base_account_budget — orçado x realizado.
            'crossovered.budget', 'crossovered.budget.lines',
            'account.budget.post',
        ],
        'vendas': [
            'sale.order', 'sale.order.line',
            'crm.lead', 'crm.stage', 'crm.team', 'crm.tag',
            'utm.campaign', 'utm.source', 'utm.medium',
            # Cabecalho/rodape do pedido — o texto que sai no
            # orcamento que o paciente le.
            #
            # CONFIRMADO por `ir_model`: existe nesta base, mesmo nao
            # estando nos fontes do `sale` — vem do `sale_management`,
            # que esta instalado.
            'sale.order.template', 'sale.order.template.line',
        ],
        'compras': [
            'purchase.order', 'purchase.order.line',
            'product.supplierinfo',
        ],
        'produtos': [
            'product.template', 'product.product', 'product.category',
            'product.pricelist', 'product.pricelist.item',
            'uom.uom', 'uom.category',
            # Menu Vendas → Configuração → Produtos.
            #
            # `product.combo` importa aqui: e o que permite montar
            # "check-up basico" como um pacote de exames, que e caso
            # real de clinica.
            # Os cinco confirmados nos fontes de `product` que o
            # Geovane exportou. `uom.category` NAO foi confirmado e
            # ficou de fora.
            'product.attribute', 'product.attribute.value',
            'product.tag', 'product.combo', 'product.combo.item',
        ],
        'estoque': [
            'stock.picking', 'stock.picking.type', 'stock.move',
            'stock.move.line', 'stock.quant', 'stock.location',
            'stock.warehouse', 'stock.lot', 'stock.valuation.layer',
        ],
        'projetos': [
            'project.project', 'project.task', 'project.task.type',
            'project.milestone',
        ],
        # RH dividido em DUAS áreas, e a divisão é sobre risco.
        #
        # `rh_cadastro` é quem trabalha aqui: nome, cargo, departamento.
        # É o que uma implantação precisa carregar, e errar custa uma
        # correção.
        #
        # `rh` guarda folha, despesa e férias — onde um engano vira
        # pagamento indevido ou saldo de férias errado. Continua
        # somente-leitura.
        #
        # Antes eram uma área só, e liberar cadastro de funcionário
        # abriria `hr.expense` junto.
        'rh_cadastro': [
            'hr.employee', 'hr.department', 'hr.job',
            # Cadastros de apoio do menu Funcionários → Configuração.
            # Todos são tabelas pequenas que a implantação preenche uma
            # vez: local de trabalho, jornada, motivo de desligamento,
            # tipo de habilidade, marcador, tipo de contrato.
            # Todos CONFIRMADOS por consulta em `ir_model` na propria
            # base — a unica fonte que nao admite suposicao:
            #
            #   SELECT model FROM ir_model WHERE model IN (...)
            #
            # Antes desta consulta, tres nomes daqui estavam errados ou
            # eram chute. O mecanismo os ignoraria em silencio, o que
            # e pior: a liberacao "funcionaria" sem liberar.
            'hr.contract.type', 'hr.work.location',
            'hr.departure.reason', 'hr.employee.category',
            'hr.skill', 'hr.skill.type', 'hr.skill.level',
            # A jornada vive no modulo `resource`, nao no `hr`, mas e
            # do menu Funcionarios → Horarios de trabalho.
            'resource.calendar', 'resource.calendar.attendance',
        ],
        'rh': [
            'hr.contract', 'hr.expense', 'hr.expense.sheet',
            'hr.leave', 'hr.leave.type',
        ],
        'producao': [
            'mrp.production', 'mrp.bom', 'mrp.bom.line', 'mrp.workorder',
            'maintenance.equipment', 'maintenance.request',
        ],
        'cadastros': [
            'res.partner', 'res.partner.category', 'res.partner.title',
            'res.users', 'res.company', 'res.groups',
            'res.country', 'res.country.state',
            # `res.city` esta PROVADO: `gz_emissao_notas_focus` faz
            # `_inherit = "res.city"`, e esse modulo carrega — heranca
            # de modelo inexistente derrubaria o registry.
            #
            # `res.bank` NAO entra aqui: ja esta na area `financeiro`,
            # e repetir modelo entre areas faz o `gz_liberar`
            # processa-lo duas vezes.
            #
            # `res.partner.id_category` (tipo de identificacao) NAO
            # existe nesta base — confirmado por `ir_model`. Vem de um
            # modulo que nao esta instalado.
            'res.city', 'res.country.group', 'res.partner.industry',
        ],
        # Cadastros da clínica — o que uma implantação precisa carregar
        # antes de a operação começar.
        #
        # Fica FORA daqui, de propósito, tudo que é registro CLÍNICO:
        # consulta, triagem, prescrição, atestado, prontuário. Aquilo
        # nasce do atendimento, não de carga — e escrita automática num
        # prontuário é o oposto do que a imutabilidade existe para
        # garantir.
        'clinica': [
            'gz.clinica.procedimento', 'gz.clinica.especialidade',
            'gz.clinica.tipo.consulta', 'gz.clinica.consultorio',
            # Convênio NÃO é modelo próprio: é `res.partner` com
            # `is_convenio=True`, e já está na área `cadastros`.
            'gz.clinica.cid10',
            'gz.clinica.substancia.alergenica',
            'gz.clinica.fechamento',
            'gz.clinica.referral.evento', 'gz.clinica.recompensa',
            'gz.clinica.profissional.disponibilidade',
            # Acrescentados depois de cruzar a allow-list com o menu
            # "Configurações da Clínica" item por item — nove dos
            # dezesseis estavam descobertos.
            'gz.clinica.profissional.ausencia',
            'gz.clinica.prescricao.template',
            'gz.clinica.prescricao.template.item',
            # Regras e mensagens de WhatsApp: CONFIGURAÇÃO de quando
            # disparar, não a mensagem enviada. O histórico de envio
            # vive em outro modelo e continua fora.
            'gz.clinica.whatsapp.rule',

            # ── Acrescentados em 30/08/2026 ──────────────────────────
            #
            # Nasceram depois desta lista e ficaram fora. Cruzei o menu
            # "Configurações da Clínica" com a allow-list de novo — a
            # mesma conferência de antes, e ela achou oito.
            #
            # Isso diz algo sobre o método: lista escrita à mão
            # envelhece toda vez que um modelo novo aparece. O
            # `gz_clinica_cobertura` existe para a conferência virar
            # pergunta em vez de tarefa.

            # Catálogo de exames e as rotinas que o médico monta.
            'gz.clinica.exame.catalogo',
            'gz.clinica.exame.painel',

            # Regra comercial do convênio — coparticipação e
            # benefícios. NÃO é dado de paciente: é o que a clínica
            # negociou com a cooperativa.
            'gz.clinica.convenio.coparticipacao',
            'gz.clinica.convenio.beneficio',

            # UC e o histórico por competência: cadastro de energia,
            # não de saúde. É de onde saem ativos e inativos.
            'gz.clinica.uc',
            'gz.clinica.uc.competencia',

            # Clube de descontos e sorteio: regra do programa.
            'gz.clinica.parceiro.desconto',
            'gz.clinica.sorteio',

            # ── 26/09/2026: auditoria de cobertura ─────────────────────
            # Configuração: categorias de painel, subcategorias de exame,
            # planos comerciais e prazos, cidades, modelos da recepção,
            # comunicados. O QUANTO cada um pode (leitura, escrita,
            # exclusão) fica em gz_mcp_clinica (RESTRICOES/COM_ESCRITA).
            'gz.clinica.exame.painel.categoria', 'gz.clinica.exame.subcategoria',
            'gz.clinica.plano.comercial', 'gz.clinica.plano.prazo',
            'gz.clinica.cidade', 'gz.recepcao.template', 'gz.clinica.comunicado',
            # Só leitura (ver RESTRICOES): reajuste, remessa, rastros e
            # operação do balcão. A AGENDA não entra aqui: a consulta
            # carrega o prontuário; ela é operada por ferramentas
            # dedicadas (agenda_*), que só tocam em data e estado.
            'gz.clinica.reajuste', 'gz.clinica.convenio.remessa',
            'gz.clinica.convenio.remessa.linha', 'gz.clinica.vinculo.evento',
            'gz.clinica.lista.espera', 'gz.clinica.pre.autorizacao',
            'gz.clinica.solicitacao.cadastro', 'gz.clinica.frequencia',
            'gz.clinica.indicacao', 'gz.clinica.resgate',
            'gz.clinica.ponto.movimento', 'gz.clinica.sorteio.numero',
            'gz.clinica.documento.revisao', 'gz.clinica.papel',
            'gz.emissao.registro', 'gz.emissao.pagamento', 'gz.emissao.link',
        ],
        # Comissão: as REGRAS, não as liquidações.
        #
        # `commission.settlement` fica de fora: liquidação nasce da
        # apuração, e criá-la à mão produziria acerto sem lastro nos
        # atendimentos.
        'comissao': [
            'commission', 'commission.section', 'commission.item',
        ],
        'sistema': [
            # Leitura de metadados permite ao assistente descobrir o schema
            # da base antes de montar domínios — reduz muito erro de campo.
            'ir.model', 'ir.model.fields', 'ir.attachment',
            'mail.message', 'mail.activity', 'mail.activity.type',
            'calendar.event', 'ir.config_parameter',
        ],
    }

    # Modelos onde escrita é aceitável para automação de rotina.
    GZ_WRITABLE_AREAS = (
        'financeiro', 'vendas', 'compras', 'produtos', 'cadastros',
        # Carga inicial: cadastro de procedimentos, especialidades,
        # convênios e as regras de comissão.
        'clinica', 'comissao',
        # Quem trabalha aqui — não a folha nem as férias.
        'rh_cadastro',
    )

    # Modelos que nunca recebem create/update/delete automaticamente, mesmo
    # dentro de áreas liberadas para escrita: alterá-los por engano compromete
    # a segurança ou a integridade contábil da base.
    GZ_NEVER_WRITE = frozenset({
        'res.users', 'res.groups', 'ir.model', 'ir.model.fields',
        'ir.config_parameter',
        # Conciliação não se desfaz apagando o registro que a representa —
        # se desfaz por `remove_move_reconcile()`, que reabre os títulos e
        # recalcula o payment_state. Apagar o full/partial deixa lançamento
        # marcado como pago sem contrapartida.
        'account.full.reconcile', 'account.partial.reconcile',
        # `res.company` fica de fora não por falta de poder do administrador,
        # mas porque existe caminho melhor para o que se quer dela: as datas
        # de bloqueio saem por `account.lock.date`, que valida o grupo e
        # escreve só os quatro campos certos. Liberar escrita genérica aqui
        # abriria ~200 campos para resolver 4 — e um deles é o
        # `uninstalled_l10n_module_ids`, que já derrubou a leitura antes.
        'res.company',
        # Definição de relatório nativa: inerte nesta base (o motor é
        # Enterprise). Legível para inspeção, não gravável — editar aqui dá
        # a impressão de configurar um relatório que ninguém vai renderizar.
        'account.report', 'account.report.line',
        'account.report.column', 'account.report.expression',
        'account.report.external.value',
    })

    @api.model
    def _gz_grant(self, model_names, read=True, create=False,
                  update=False, delete=False, unlink=False,
                  preservar_existentes=False):
        """Cria ou atualiza regras de acesso para *model_names*.

        Args:
            preservar_existentes: quando True, regras já existentes são
                deixadas intactas. Usado pelo seeding de instalação para não
                desfazer o que o administrador configurou — o XML de dados
                roda a cada atualização do módulo, e sobrescrever ali apagaria
                silenciosamente as permissões concedidas pelos botões.

        Modelos inexistentes na base são ignorados. Retorna um resumo com o
        que foi criado, atualizado, preservado e ignorado.
        """
        ir_model = self.env['ir.model'].sudo()
        criados, atualizados, ignorados, preservados = [], [], [], []
        for model_name in model_names:
            if model_name not in self.env:
                ignorados.append(model_name)
                continue
            model_rec = ir_model.search([('model', '=', model_name)], limit=1)
            if not model_rec:
                ignorados.append(model_name)
                continue
            vals = {
                'active': True,
                'allow_read': read,
                'allow_create': create,
                'allow_update': update,
                'allow_delete': delete,
                'allow_unlink': unlink,
            }
            rule = self.sudo().with_context(active_test=False).search(
                [('model_id', '=', model_rec.id)], limit=1
            )
            if rule:
                if preservar_existentes:
                    preservados.append(model_name)
                    continue
                rule.write(vals)
                atualizados.append(model_name)
            else:
                self.sudo().create(dict(vals, model_id=model_rec.id))
                criados.append(model_name)
        return {
            'criados': criados,
            'atualizados': atualizados,
            'preservados': preservados,
            'ignorados': ignorados,
        }

    @api.model
    def gz_liberar(self, areas=None, escrita=False, exclusao=False,
                   preservar_existentes=False):
        """Libera o acesso das ferramentas de IA por área funcional.

        Args:
            areas: lista de chaves de ``GZ_AREAS``; ``None`` = todas.
            escrita: também concede create/update nas áreas classificadas
                como graváveis (respeitando ``GZ_NEVER_WRITE``).
            exclusao: também concede delete/unlink. Requer ``escrita=True``.
            preservar_existentes: não toca em regras já existentes. O seeding
                de instalação usa True; os botões da interface usam False,
                porque ali a sobrescrita é a intenção explícita do usuário.

        Returns:
            dict com o resumo da operação.
        """
        if exclusao and not escrita:
            raise UserError(_(
                'Liberar exclusão exige liberar escrita — '
                'chame com escrita=True.'
            ))
        areas = areas or list(self.GZ_AREAS)
        desconhecidas = [a for a in areas if a not in self.GZ_AREAS]
        if desconhecidas:
            raise UserError(_('Área(s) desconhecida(s): %s. Válidas: %s') % (
                ', '.join(desconhecidas), ', '.join(self.GZ_AREAS)
            ))

        resumo = {'criados': [], 'atualizados': [], 'preservados': [],
                  'ignorados': []}
        for area in areas:
            modelos = self.GZ_AREAS[area]
            pode_escrever = escrita and area in self.GZ_WRITABLE_AREAS
            # Modelos sensíveis ficam somente-leitura mesmo em área gravável.
            graváveis = [m for m in modelos if m not in self.GZ_NEVER_WRITE]
            protegidos = [m for m in modelos if m in self.GZ_NEVER_WRITE]

            lotes = []
            if graváveis:
                lotes.append((graváveis, pode_escrever))
            if protegidos:
                lotes.append((protegidos, False))

            for modelos_lote, escrever in lotes:
                parcial = self._gz_grant(
                    modelos_lote,
                    read=True,
                    create=escrever,
                    update=escrever,
                    delete=escrever and exclusao,
                    unlink=escrever and exclusao,
                    preservar_existentes=preservar_existentes,
                )
                for chave in resumo:
                    resumo[chave] += parcial[chave]

        _logger.info(
            'GZ MCP: allow-list — %s criados, %s atualizados, %s preservados, '
            '%s ignorados',
            len(resumo['criados']), len(resumo['atualizados']),
            len(resumo['preservados']), len(resumo['ignorados']),
        )
        return resumo

    # ------------------------------------------------------------------
    # Botões da interface
    # ------------------------------------------------------------------
    def action_gz_liberar_leitura(self):
        """Botão: leitura em todas as áreas, sem qualquer escrita."""
        resumo = self.gz_liberar(escrita=False)
        return self._gz_notificar(_('Leitura liberada em todas as áreas'), resumo)

    def action_gz_liberar_operacao(self):
        """Botão: leitura + criação/edição nas áreas operacionais.

        Não concede exclusão. É a configuração recomendada para o dia a dia:
        permite lançar notas, criar faturas e conciliar, mas não apagar nada.
        """
        resumo = self.gz_liberar(escrita=True, exclusao=False)
        return self._gz_notificar(_('Leitura e escrita liberadas'), resumo)

    def action_gz_liberar_total(self):
        """Botão: tudo, incluindo exclusão. Use com consciência."""
        resumo = self.gz_liberar(escrita=True, exclusao=True)
        return self._gz_notificar(
            _('Acesso total liberado (inclui exclusão)'), resumo, warning=True
        )

    def _gz_notificar(self, titulo, resumo, warning=False):
        mensagem = _('%(criados)s regras criadas, %(atualizados)s atualizadas. '
                     '%(ignorados)s modelos ignorados (app não instalado).') % {
            'criados': len(resumo['criados']),
            'atualizados': len(resumo['atualizados']),
            'ignorados': len(resumo['ignorados']),
        }
        if resumo.get('preservados'):
            mensagem += _(' %s regras preservadas.') % len(resumo['preservados'])
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': titulo,
                'message': mensagem,
                'type': 'warning' if warning else 'success',
                'sticky': warning,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
