# -*- coding: utf-8 -*-
"""Registro e dispatch das ferramentas MCP deste módulo.

Este arquivo guarda três coisas, e só elas:

1. O **registro** ``_GZ_BUILTIN_TOOLS`` e o decorador ``gz_mcp_tool``,
   importados por todos os arquivos ``mcp_*.py`` que declaram
   ferramentas.
2. O **dispatch** (``_execute_builtin``), que decide se a chamada vai
   para uma ferramenta deste módulo ou para a built-in do upstream.
3. Os **utilitários de empresa** compartilhados por todas as
   ferramentas: ``_gz_env``, ``_gz_com_empresa``, ``_gz_resolver_empresas``.

O que saiu daqui, e por quê:

* ``mcp_orm.py`` — implementação de ``search_records`` e ``model_schema``,
  com projeção, paginação, modo estrito e introspecção.
* ``gz_areas.py`` — ``GZ_AREAS``, ``GZ_NEVER_WRITE`` e a liberação em
  massa de ``ai.tool.access``.

A divisão veio quando o arquivo passou de 1.100 linhas acumulando as
três responsabilidades, às vésperas de crescer de novo com as
ferramentas de lote. Cada parte cresce por motivo próprio: a allow-list
quando entra módulo novo, o núcleo ORM quando o assistente precisa de
outra forma de ler, o dispatch quase nunca.

O decorador continua aqui de propósito: doze arquivos fazem
``from .ai_tool_core import gz_mcp_tool``, e mover isso trocaria doze
importações para ganhar nada.
"""
import logging

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Preenchido pelos módulos irmãos via @gz_mcp_tool. Mapeia nome da ferramenta
# MCP -> nome do método em ai.tool que a implementa.
_GZ_BUILTIN_TOOLS = {}


def gz_mcp_tool(tool_name):
    """Registra um método de ``ai.tool`` como ferramenta MCP nomeada.

    Usado no lugar do decorator ``@ai_tool`` original porque aquele deriva o
    modelo alvo de ``func.__qualname__`` (nome da *classe* Python), o que não
    resolve para modelos Odoo cujo nome contém pontos.
    """
    def decorator(func):
        _GZ_BUILTIN_TOOLS[tool_name] = func.__name__
        # FIX-2 (0811p): ferramenta só se chama pelo `execute` (rota MCP,
        # consentimento, log). Cinco handlers têm nome público
        # (`gz_usuario_criar`, `gz_modulo_instalar`, `gz_configuracao_*`) e
        # eram chamáveis por RPC direto; marcado aqui, num ponto só, nenhum é
        # — inclusive os das pontes (`gz_conciliacao_mcp` etc.), que usam
        # este decorador. É o `@api.private` do Odoo 19
        # (`odoo/orm/decorators.py:328`).
        func._api_private = True
        return func
    return decorator


class AiTool(models.Model):
    _inherit = 'ai.tool'

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------
    def _execute_builtin(self, parameters):
        """Intercepta as ferramentas GZ antes do dispatch genérico.

        As ferramentas deste módulo não seguem a assinatura ``(model, params)``
        das built-ins originais — várias nem recebem um modelo — então são
        tratadas antes da validação de ``model`` feita pelo super().

        As built-ins genéricas também passam a receber contexto de empresa.
        Antes caíam direto no super(), que só faz ``with_user()``: sem
        ``allowed_company_ids``, ``env.companies`` cai para
        ``user.company_ids`` e o resultado varre todas sem dizer. Para
        leitura isso é o comportamento desejado — mas declarado. Para
        escrita, o resolvedor exige empresa explícita.
        """
        parameters = parameters or {}
        handler_name = _GZ_BUILTIN_TOOLS.get(self.name)
        if handler_name:
            # Resolve a empresa UMA vez e fixa no contexto, antes de o
            # handler rodar. Ver _gz_resolver_empresa: sem isto, cada
            # ferramenta operava numa empresa diferente da que declarava.
            ferramenta = self._gz_com_empresa(parameters)
            _logger.info('GZ MCP: executando %s na empresa %s',
                         self.name, ferramenta.env.company.name)
            return getattr(ferramenta, handler_name)(parameters)
        if self.name in self._BUILTIN_OPERATION or self.name == 'analyze_records':
            ferramenta = self._gz_generica_com_empresa(parameters)
            return super(AiTool, ferramenta)._execute_builtin(parameters)
        # ask_ai e afins não tocam a base: nada a resolver.
        return super()._execute_builtin(parameters)

    # Ferramentas que ESCREVEM nunca operam em mais de uma empresa. Um
    # lançamento pertence a uma companhia; "baixar os títulos de todas" é
    # pedido que não existe em contabilidade, e aceitar produziria
    # movimento na empresa errada sem que ninguém tivesse escolhido.
    _GZ_TOOLS_MULTIEMPRESA = {
        'titulos_listar', 'posicao_financeira', 'nfe_recebidas_listar',
        'fluxo_projetado', 'alertas_recentes', 'fechamento_situacao',
        'cobranca_situacao', 'contratos_listar', 'conciliacao_memoria',
        'nota_status', 'acerto_fornecedor', 'conciliacao_desempenho', 'conciliacao_revisar',
        # A11 (09/10/2026): só LÊ, e o schema sempre prometeu company_ids
        # ("várias geram a coluna Grupo") — recusava por não estar aqui.
        'relatorio_gerencial',
        # titulos_pagar_bloco fica FORA: um pagamento sai de UMA empresa.
        # cobranca_enviar e cobranca_suspender ficam FORA de propósito:
        # disparar cobrança "em todas as empresas" é pedido que não
        # existe. A régua é da empresa, o e-mail sai em nome dela, e o
        # cliente receberia cobrança de quem não reconhece.
    }

    def _gz_com_empresa(self, parameters):
        """Devolve self com usuário efetivo e empresa fixados.

        O problema que isto resolve
        ---------------------------
        ``_user_model`` do upstream faz ``with_user(uid)`` — troca o
        usuário e **não** define a empresa ativa. Sem
        ``allowed_company_ids`` no contexto, o Odoo assume *todas* as
        empresas às quais o usuário tem acesso.

        Na rota MCP o env é do usuário Público, então o contexto não traz
        empresa nenhuma. Resultado: ``_gz_company()`` devolvia UMA empresa
        enquanto os ``search`` devolviam registros de TODAS. Um gestor com
        matriz e três filiais pedia a posição financeira e recebia o caixa
        das quatro somado como se fosse um.

        Fixar ``allowed_company_ids`` com uma única empresa torna toda
        ``ir.rule`` determinística: o que a ferramenta declara é o que ela
        lê.
        """
        empresas = self._gz_resolver_empresas(parameters)
        return self.with_user(self._effective_uid()).with_company(
            empresas[:1]
        ).with_context(
            allowed_company_ids=empresas.ids,
            gz_empresas_da_chamada=empresas.ids,
        )

    def _gz_resolver_empresas(self, parameters):
        """Empresas em que a ferramenta vai operar.

        **Segregação é o padrão.** Sem parâmetro, opera na empresa
        principal do usuário e só nela. Consolidar exige pedido explícito,
        porque somar empresas distintas produz um número que parece certo
        e não é — e o custo de descobrir isso depois é alto.

        Três formas de pedir:

        * ``company_id`` — uma empresa específica;
        * ``company_ids`` — uma lista;
        * ``consolidado: true`` — todas as empresas do usuário.

        Todas validadas contra ``user.company_ids``: aceitar id arbitrário
        driblaria as regras de registro por parâmetro, que é a forma mais
        silenciosa de furar isolamento.

        Ferramentas que escrevem nunca recebem mais de uma — ver
        ``_GZ_TOOLS_MULTIEMPRESA``.
        """
        usuario = self.env['res.users'].sudo().browse(self._effective_uid())
        permitidas = usuario.company_ids
        Company = self.env['res.company'].sudo()

        def _validar(ids):
            pedidas = Company.browse([int(i) for i in ids])
            negadas = pedidas - permitidas
            if negadas:
                raise UserError(_(
                    'O usuário %(user)s não tem acesso a: %(negadas)s.\n\n'
                    'Empresas disponíveis: %(lista)s'
                ) % {
                    'user': usuario.name,
                    'negadas': ', '.join(negadas.mapped('name')),
                    'lista': ', '.join(
                        '%s (id %s)' % (c.name, c.id) for c in permitidas),
                })
            return pedidas

        multi_permitido = self.name in self._GZ_TOOLS_MULTIEMPRESA
        pediu_varias = bool(
            parameters.get('consolidado') or parameters.get('company_ids'))

        if pediu_varias and not multi_permitido:
            raise UserError(_(
                'A ferramenta %s opera em uma empresa por vez.\n\n'
                'Lançamento, baixa e conciliação pertencem a uma companhia: '
                'executar "em todas" produziria movimento na empresa errada '
                'sem que ninguém tivesse escolhido. Informe company_id.'
            ) % self.name)

        if parameters.get('company_ids') and multi_permitido:
            return _validar(parameters['company_ids'])

        if parameters.get('consolidado') and multi_permitido:
            return permitidas

        # A FASE DE APLICAÇÃO HERDA A EMPRESA DO PLANO (20/09/2026).
        #
        # Defeito observado em `gravar_lote`, `extrato_lancar` e nas
        # demais ferramentas de duas fases: a chamada COM token não
        # repete `company_id`, cai no padrão do fim deste método —
        # empresa principal do usuário — e aplica o plano na empresa
        # errada.
        #
        # Em `extrato_lancar` isso produziu o erro falso "A empresa MFU
        # não tem diário do tipo Diversos". O diário 120 existe, está
        # ativo e é `type = general`; a busca é que rodava em FOR.
        # Repetir `company_id` junto do token contornava, o que fazia a
        # causa parecer outra.
        #
        # Pior que o erro visível é o silencioso: campo dependente de
        # empresa — `property_account_payable_id`,
        # `property_account_expense_id` — gravado no contexto errado não
        # levanta nada. Grava na empresa que não era, e ninguém descobre
        # até o balancete não fechar.
        #
        # O plano já guardava `company_id` desde sempre. Faltava alguém
        # LER. A correção mora aqui, e não dentro de cada ferramenta,
        # porque a causa é uma só — espalhá-la por dez arquivos garante
        # que o décimo primeiro nasça com o defeito de volta.
        #
        # `search` direto e não `gz_resgatar`: este não é o lugar de
        # recusar token expirado, já aplicado ou de outro usuário. Isso
        # é trabalho do `gz_resgatar`, que a ferramenta chama em seguida
        # e com mensagens muito melhores. Token inexistente aqui não faz
        # nada, e a recusa vem de lá.
        if parameters.get('token'):
            empresa = self._gz_empresa_do_plano(parameters['token'])
            if empresa:
                pedida = parameters.get('company_id')
                if pedida and int(pedida) != empresa.id:
                    # Divergência é erro de quem chama, não preferência.
                    # Aplicar o plano numa empresa diferente da que foi
                    # planejada grava movimento onde ninguém olhou.
                    raise UserError(_(
                        'O plano foi montado em %(plano)s e a chamada pede '
                        '%(pedida)s.\n\nO token vale para a empresa em que '
                        'foi planejado. Omita company_id na confirmação — '
                        'ela é herdada do plano — ou planeje de novo na '
                        'empresa certa.'
                    ) % {
                        'plano': empresa.display_name,
                        'pedida': Company.browse(int(pedida)).display_name,
                    })
                return _validar(empresa.ids)

        if parameters.get('company_id'):
            return _validar([parameters['company_id']])

        # Padrão: segregado, na empresa principal do usuário.
        return usuario.company_id or permitidas[:1]

    def _gz_empresa_do_plano(self, token):
        """Empresa em que o plano foi montado, ou vazio se não houver.

        Silencioso de propósito: qualquer recusa relativa ao token
        pertence ao `gz_resgatar`. Aqui só se responde "em que empresa
        isto foi planejado".
        """
        if 'gz.mcp.plano' not in self.env:
            return self.env['res.company'].browse()
        plano = self.env['gz.mcp.plano'].sudo().search(
            [('token', '=', token)], limit=1)
        return plano.company_id

    def _gz_empresas_da_chamada(self):
        """Empresas em que esta chamada está operando."""
        ids = self.env.context.get('gz_empresas_da_chamada')
        if ids:
            return self.env['res.company'].sudo().browse(ids)
        return self.env.company

    def _gz_bloco_empresas(self):
        """Identificação das empresas, para o topo do retorno.

        Vai em toda resposta de leitura financeira. Sem isso, quem lê o
        número não tem como saber de que empresa ele é — e numa base
        multiempresa essa é a primeira pergunta.
        """
        empresas = self._gz_empresas_da_chamada()
        return {
            'empresa': (empresas[:1].name if len(empresas) == 1
                        else _('%s empresas consolidadas') % len(empresas)),
            'empresa_ids': empresas.ids,
            'consolidado': len(empresas) > 1,
            'empresas': empresas.mapped('name') if len(empresas) > 1 else [],
        }

    # ------------------------------------------------------------------
    # Utilitários compartilhados pelas ferramentas GZ
    # ------------------------------------------------------------------
    def _gz_env(self, model_name, operation='read'):
        """Modelo vinculado ao usuário e à empresa da chamada.

        Diferente do ``_user_model`` do upstream, que só troca o usuário:
        aqui o env já vem com ``allowed_company_ids`` fixado numa empresa
        (ver ``_gz_com_empresa``), então as regras de registro avaliam
        contra ela e o resultado é determinístico.
        """
        if model_name not in self.env:
            raise UserError(_('Modelo %s não existe nesta base.') % model_name)
        self._check_model_access(model_name, operation)
        # self já foi passado por _gz_com_empresa no dispatch; basta trocar
        # o modelo preservando usuário, empresa e contexto.
        return self.env[model_name]

    def _gz_company(self):
        """Empresa principal da chamada.

        Para ferramentas que escrevem, é *a* empresa — o resolvedor
        garante que só há uma. Para leitura consolidada, é a primeira; use
        ``_gz_empresas_da_chamada()`` quando precisar de todas.
        """
        return self.env.company
