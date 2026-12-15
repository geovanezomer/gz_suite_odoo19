# -*- coding: utf-8 -*-
"""Contrato com o ``gz_mcp``.

Este módulo estende `ai.tool` de um addon de terceiro (Cybrosys) e depende
de detalhes internos dele: sobrescreve `_execute_builtin` e
`_builtin_search_records`, e chama `_sanitize_domain`, `_check_model_access`,
`_user_model` e `_effective_uid`. Nada disso é API pública com garantia de
estabilidade — é o interior de um addon que atualiza no ritmo do fornecedor.

Até esta suíte, essa fragilidade existia apenas como comentário no código.
Comentário não falha o build. Aqui ela falha.

**O que fazer quando um destes testes quebrar:** não é para "consertar o
teste". É o sinal de que o `gz_mcp` mudou por baixo e que
``ai_tool_core.py`` precisa ser relido contra a versão nova. O teste
quebrado é o aviso chegando na hora certa, em vez de um AccessError
enigmático em produção.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init
"""
import inspect

from odoo.tests.common import TransactionCase
from odoo.tests import tagged

from odoo.addons.gz_mcp.models.ai_tool import CHAVE_COMO, MARCA_MCP
from odoo.addons.gz_mcp.models.ai_tool_core import (
    _GZ_BUILTIN_TOOLS,
)


@tagged('post_install', '-at_install')
class TestContratoMcp(TransactionCase):
    """Cada teste fixa uma premissa que ``ai_tool_core.py`` assume."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env['ai.tool']

    # ── 1. Os modelos estendidos existem ──────────────────────────────

    def test_modelos_do_upstream_existem(self):
        self.assertIn('ai.tool', self.env,
                      'ai_tool_core.py faz _inherit deste modelo.')
        self.assertIn('ai.tool.access', self.env,
                      'A liberação em massa de permissões estende este.')

    # ── 2. Métodos consumidos, com a assinatura esperada ──────────────

    def _assinatura(self, metodo):
        return list(inspect.signature(
            getattr(type(self.Tool), metodo)).parameters)

    def test_sanitize_domain_recebe_domain_e_model(self):
        """``_builtin_search_records`` chama com (domain, model), nesta ordem."""
        self.assertEqual(self._assinatura('_sanitize_domain'),
                         ['self', 'domain', 'model'])

    def test_check_model_access_recebe_nome_e_operacao(self):
        """``_gz_env`` chama com (model_name, operation)."""
        self.assertEqual(self._assinatura('_check_model_access'),
                         ['self', 'model_name', 'operation'])

    def test_user_model_recebe_nome_do_modelo(self):
        """``_gz_env`` devolve o retorno deste método."""
        self.assertEqual(self._assinatura('_user_model'),
                         ['self', 'model_name'])

    def test_effective_uid_nao_recebe_argumentos(self):
        """Usado por ``_gz_company`` e pelo estorno via wizard."""
        self.assertEqual(self._assinatura('_effective_uid'), ['self'])

    def test_execute_builtin_recebe_apenas_parameters(self):
        """A sobrescrita em ai_tool_core repassa ao super com esta assinatura."""
        self.assertEqual(self._assinatura('_execute_builtin'),
                         ['self', 'parameters'])

    def test_builtin_search_records_recebe_model_e_parameters(self):
        """A sobrescrita substitui este método inteiro."""
        self.assertEqual(self._assinatura('_builtin_search_records'),
                         ['self', 'model', 'parameters'])

    # ── 3. Premissas de comportamento ─────────────────────────────────

    def test_effective_uid_le_mcp_user_id_do_contexto(self):
        """Na rota MCP o env é do usuário Público e o real vem no contexto.

        Se o upstream trocar a chave, as ferramentas GZ passam a agir como
        Público — sem erro imediato, e com o resultado errado.
        """
        outro = self.env['res.users'].create({
            'name': 'Usuário MCP Teste',
            'login': 'mcp_contrato_teste',
        })
        # FIX-2 (0811p): só com a marca da rota MCP; sem ela, o usuário real.
        tool = self.Tool.with_context(mcp_user_id=outro.id,
                                      **{CHAVE_COMO: MARCA_MCP})
        self.assertEqual(tool._effective_uid(), outro.id)
        self.assertEqual(self.Tool._effective_uid(), self.env.uid)
        self.assertEqual(self.Tool.with_context(
            mcp_user_id=outro.id)._effective_uid(), self.env.uid)

    def test_execute_builtin_despacha_pelo_nome_da_ferramenta(self):
        """A interceptação em ai_tool_core acontece ANTES do super.

        Isso só é seguro porque o upstream decide o handler a partir de
        ``self.name``. Se passasse a decidir por outra coisa — o modelo, um
        campo novo —, a interceptação por nome deixaria de casar.
        """
        fonte = inspect.getsource(
            getattr(type(self.Tool), '_execute_builtin').__wrapped__
            if hasattr(getattr(type(self.Tool), '_execute_builtin'), '__wrapped__')
            else type(self.Tool)._execute_builtin)
        self.assertIn('self.name', fonte)

    def test_allow_list_gate_existe_e_cobre_as_operacoes_basicas(self):
        """``_gz_env`` depende deste portão para as ferramentas GZ.

        As ferramentas deste módulo são interceptadas antes do super, então
        **não** passam pelo gate automático do upstream — cada uma chama
        ``_gz_env``, que chama ``_check_model_access``. Se o upstream
        remover o conceito, as ferramentas GZ perdem a allow-list.
        """
        self.assertTrue(hasattr(type(self.Tool), '_BUILTIN_OPERATION'))
        esperado = {'search_records', 'create_record', 'update_record',
                    'delete_record', 'unlink_record'}
        self.assertTrue(
            esperado.issubset(set(type(self.Tool)._BUILTIN_OPERATION)),
            'O mapa de operações do upstream encolheu.')

    def test_decorator_original_ainda_deriva_nome_do_qualname(self):
        """Motivo declarado para o ``gz_mcp_tool`` existir.

        Se o upstream passar a aceitar nome explícito de forma utilizável, o
        decorator próprio deixa de ser necessário e o fork encolhe. Este
        teste é o gatilho para reavaliar — falhar aqui é boa notícia.
        """
        from odoo.addons.gz_mcp.models.ai_tool import ai_tool
        fonte = inspect.getsource(ai_tool)
        self.assertIn('__qualname__', fonte)

    # ── 4. Coerência interna do fork ──────────────────────────────────

    def test_toda_ferramenta_registrada_tem_metodo(self):
        for nome, metodo in _GZ_BUILTIN_TOOLS.items():
            self.assertTrue(
                hasattr(type(self.Tool), metodo),
                'Ferramenta %s aponta para %s, que não existe.'
                % (nome, metodo))

    def test_toda_ferramenta_registrada_tem_record_ai_tool(self):
        """Python e XML precisam concordar.

        Ferramenta registrada em ``_GZ_BUILTIN_TOOLS`` sem record em
        ``data/gz_ai_tools.xml`` nunca aparece para o assistente. O contrário
        — record sem handler — cai no super e devolve erro genérico.
        """
        registradas = set(_GZ_BUILTIN_TOOLS)
        declaradas = set(self.Tool.search([
            ('implementation', '=', 'builtin'),
            ('name', 'in', list(registradas)),
        ]).mapped('name'))
        self.assertFalse(
            registradas - declaradas,
            'Registradas em Python e ausentes do XML: %s'
            % sorted(registradas - declaradas))

    def test_ferramentas_declaradas_tem_schema(self):
        """Sem ``input_schema`` o assistente chuta os parâmetros."""
        sem_schema = self.Tool.search([
            ('name', 'in', list(_GZ_BUILTIN_TOOLS)),
            '|', ('input_schema', '=', False), ('input_schema', '=', ''),
        ])
        self.assertFalse(
            sem_schema, 'Sem input_schema: %s' % sem_schema.mapped('name'))

    def test_ferramentas_de_efeito_definitivo_exigem_consentimento(self):
        """Consentimento onde o efeito não é trivialmente reversível.

        O critério não é "escreve no banco" — ``nfe_lancar`` e
        ``ofx_importar`` também escrevem, mas produzem rascunho e linha de
        extrato, ambos revisáveis e descartáveis antes de virarem
        contabilidade. Exigir confirmação neles transformaria o
        consentimento em clique automático, que é como um controle deixa de
        controlar.

        A lista abaixo é o outro grupo: posta lançamento, concilia,
        manifesta à Receita ou muda configuração que rege todos os
        lançamentos futuros.
        """
        definitivas = {
            'titulo_baixar',        # posta pagamento e concilia
            'conciliar_aplicar',    # concilia extrato com título
            'pagamento_cancelar',   # desfaz conciliação
            'move_lancar',          # posta lançamento contábil
            'move_estornar',        # posta estorno
            'nfe_recebida_manifestar',  # declaração à Receita Federal
            'configurar_contas',    # define a conta de todo encargo futuro
        }
        registradas = definitivas & set(_GZ_BUILTIN_TOOLS)
        self.assertTrue(registradas, 'Nenhuma ferramenta definitiva registrada?')
        sem_consentimento = self.Tool.search([
            ('name', 'in', list(registradas)),
            ('requires_user_consent', '=', False),
        ])
        self.assertFalse(
            sem_consentimento,
            'Efeito definitivo sem consentimento: %s'
            % sem_consentimento.mapped('name'))
