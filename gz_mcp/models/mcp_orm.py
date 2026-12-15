# -*- coding: utf-8 -*-
"""Núcleo ORM do gateway MCP: busca, projeção, paginação e introspecção.

Separado do ``ai_tool_core`` porque são responsabilidades distintas com
ritmos de mudança distintos: ali fica o *dispatch* (qual ferramenta
atende qual chamada) e os utilitários de empresa; aqui, a implementação
das ferramentas genéricas de ORM.

Este arquivo é o caminho por onde passa toda leitura do assistente sobre
a base. Um defeito aqui não aparece como erro — aparece como número
errado numa conversa. Daí o modo estrito, o envelope com ``truncado`` e
a declaração do escopo de empresa em toda resposta.

**Ordem de carga importa.** Este módulo precisa ser importado DEPOIS de
``ai_tool_core`` no ``models/__init__.py``: ele importa o decorador
``gz_mcp_tool`` de lá, e o MRO resultante deixa esta classe à frente da
do core — que é o necessário para ``_builtin_search_records`` daqui
sobrescrever a do upstream sem interferir no ``super()`` do dispatch.
"""
import logging

from odoo import _, api, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolOrm(models.Model):
    _inherit = 'ai.tool'

    # ------------------------------------------------------------------
    # 1. Correção: AccessError espúrio no search_records
    # ------------------------------------------------------------------
    # A implementação original lê *todos* os campos não-binários do modelo:
    #
    #     safe_fields = [f for f, d in model._fields.items() if d.type != 'binary']
    #     return model.search(domain, limit=...).read(safe_fields)
    #
    # Isso inclui campos computados dos mixins mail.thread / mail.activity /
    # rating / website.seo. O cálculo desses campos dispara um flush do ORM que,
    # no contexto da rota MCP (env raiz = usuário Público, usuário real aplicado
    # via with_user), tenta gravar como Público e levanta:
    #
    #     "Failed to write field res.partner.message_partner_ids
    #      Usuário Publico (id=3) não tem 'leitura' acesso a: Contato"
    #
    # A mensagem sugere falta de permissão do usuário autenticado, mas o
    # usuário está correto — o problema é a leitura de campos que nunca
    # deveriam entrar no payload. Além de corrigir o erro, excluí-los reduz
    # drasticamente o tamanho da resposta.
    _GZ_SKIP_FIELD_PREFIXES = (
        'message_', 'activity_', 'website_message', 'rating_',
        'website_meta_', 'access_token', 'access_url', 'access_warning',
    )
    _GZ_SKIP_FIELD_NAMES = frozenset({
        'seo_name', 'is_published', 'website_id', 'website_url',
        'image_1920', 'image_1024', 'image_512', 'image_256', 'image_128',
        'avatar_1920', 'avatar_1024', 'avatar_512', 'avatar_256', 'avatar_128',
    })

    # Teto absoluto de registros por chamada. Não é sobre carga no servidor —
    # é sobre a janela de contexto do assistente do outro lado. Acima disso a
    # resposta não cabe, e o que "não cabe" costuma ser truncado em silêncio
    # por alguma camada intermediária, produzindo uma leitura parcial que
    # parece completa. Melhor recusar e paginar explicitamente.
    _GZ_LIMITE_MAXIMO = 2000
    _GZ_LIMITE_PADRAO = 5
    # Teto da contagem. `search_count` sem limite é um COUNT(*) na tabela
    # inteira, e em `account.move.line` de uma base com anos de movimento
    # isso custa caro para produzir um número que quase sempre só serve
    # para dizer "tem mais". Acima do teto devolvemos `total_minimo`, que é
    # honesto, em vez de um total exato que ninguém pediu.
    _GZ_CONTAGEM_MAXIMA = 10000

    # Operadores em que o Odoo envolve o valor em %...%. É a armadilha que
    # fez `[["code","not like","1%"]]` devolver "códigos que não contêm o
    # dígito 1 em lugar nenhum" (19 registros) em vez de "que não começam
    # com 1" (612). Não bloqueamos — o operador é legítimo —, avisamos.
    _GZ_OPERADORES_CURINGA = ('like', 'not like', 'ilike', 'not ilike')

    @api.model
    def _gz_inteiro(self, valor, nome, padrao=0, minimo=0):
        """Converte parâmetro numérico com erro que ensina o que fazer.

        ``int(parameters.get('limit'))`` cru transformava ``"limit": "todos"``
        em ``invalid literal for int()`` embrulhado em "Tool Execution
        Failed" — o tipo exato de erro que não diz nada a quem chamou.
        """
        if valor in (None, '', False):
            return padrao
        try:
            return max(minimo, int(valor))
        except (TypeError, ValueError):
            raise UserError(_(
                "O parâmetro '%(nome)s' precisa ser um número inteiro. "
                "Recebido: %(valor)s."
            ) % {'nome': nome, 'valor': repr(valor)})

    @api.model
    def _gz_order_estavel(self, order, model):
        """Ordenação com desempate único, obrigatória ao paginar.

        ``offset`` só é correto sobre uma ordenação total. O ``_order`` de
        boa parte dos modelos do ``account`` não é único (``date desc``,
        ``code``), e o PostgreSQL não garante desempate consistente entre
        duas consultas. Paginando 1.093 contas em seis chamadas, registro
        podia repetir numa página e sumir de outra — em silêncio, que é
        exatamente o modo de falha que esta revisão existe para eliminar.
        """
        base = (order or model._order or 'id').strip()
        campos = [p.strip().split()[0] for p in base.split(',') if p.strip()]
        if 'id' in campos:
            return base
        return '%s, id asc' % base

    # ------------------------------------------------------------------
    # Empresa nas ferramentas genéricas
    # ------------------------------------------------------------------
    # As ferramentas GZ passam por `_gz_com_empresa`, que segrega por
    # padrão. As genéricas caíam direto no super(), que só faz
    # `with_user()` — sem empresa no contexto, `env.companies` cai para
    # `user.company_ids` e a busca varre todas.
    #
    # Aqui isso é **desejado** para leitura: o administrador analisa uma ou
    # outra empresa conforme a pergunta, e restringir por padrão obrigaria
    # a informar o id toda vez. O que não é aceitável é o número sair sem
    # dizer de onde veio — por isso o envelope passa a declarar as empresas
    # do escopo, e a avisar quando há mais de uma.
    #
    # Escrita é o oposto: um lançamento pertence a UMA companhia, e gravar
    # "na empresa que o ORM escolher" produz movimento na empresa errada
    # sem que ninguém tenha decidido.
    #
    # A exigência vale só para `create`, que é onde a empresa é de fato
    # *escolhida*. Em update/delete/unlink o registro já existe e carrega a
    # própria empresa; ali o contexto só afeta a visibilidade por ir.rule, e
    # enxergar todas é o comportamento desejado. Exigir company_id para
    # apagar um registro que já tem dono seria atrito sem ganho.
    _GZ_OPERACOES_QUE_ESCOLHEM_EMPRESA = ('create',)

    def _gz_empresas_genericas(self, parameters, operacao='read'):
        """Empresas em que a ferramenta genérica vai operar."""
        usuario = self.env['res.users'].sudo().browse(self._effective_uid())
        permitidas = usuario.company_ids
        Company = self.env['res.company'].sudo()

        pedidas = parameters.get('company_ids')
        if not pedidas and parameters.get('company_id'):
            pedidas = [parameters['company_id']]
        if pedidas:
            escolhidas = Company.browse([
                self._gz_inteiro(i, 'company_id', minimo=1) for i in pedidas])
            negadas = escolhidas - permitidas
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
            return escolhidas

        if (operacao in self._GZ_OPERACOES_QUE_ESCOLHEM_EMPRESA
                and len(permitidas) > 1
                and self._gz_modelo_tem_empresa(parameters.get('model'))
                and not (parameters.get('values') or {}).get('company_id')):
            raise UserError(_(
                'Esta base tem %(n)s empresas e o registro nasce em uma '
                'delas. Pergunte ao usuário em qual empresa criar e informe '
                'company_id na chamada, ou company_id dentro de values.\n\n'
                'Empresas: %(lista)s\n\nNada foi gravado.'
            ) % {
                'n': len(permitidas),
                'lista': ', '.join(
                    '%s (id %s)' % (c.name, c.id) for c in permitidas),
            })

        # Leitura sem pedido explícito: todas as empresas do usuário. O
        # envelope declara quais são, e avisa quando é mais de uma.
        return permitidas or usuario.company_id

    @api.model
    def _gz_modelo_tem_empresa(self, model_name):
        """Se o modelo é segregado por empresa.

        Sem isto, gravar em `res.partner` ou `product.template` — que são
        compartilhados — passaria a exigir company_id sem motivo.
        """
        if not model_name or model_name not in self.env:
            return False
        return 'company_id' in self.env[model_name]._fields

    def _gz_generica_com_empresa(self, parameters):
        """Self com usuário, empresas e ``active_test`` fixados."""
        operacao = self._BUILTIN_OPERATION.get(self.name, 'read')
        empresas = self._gz_empresas_genericas(parameters, operacao)
        return self.with_user(self._effective_uid()).with_company(
            empresas[:1]
        ).with_context(
            allowed_company_ids=empresas.ids,
            gz_empresas_da_chamada=empresas.ids,
            # Arquivado é invisível para o `search` por padrão. Sem isto,
            # arquivar 151 contas e depois conferir o que foi arquivado
            # é impossível pelo mesmo caminho que arquivou.
            active_test=not parameters.get('incluir_arquivados'),
        )

    @api.model
    def _gz_modo_estrito(self, parameters=None):
        """Se campo/domínio inválido deve levantar erro em vez de ser ignorado.

        Padrão configurável em ``mcp_gateway.busca_estrita`` (default: ligado),
        sobreponível por chamada com ``estrito``.

        **Por que o default é ligado.** O comportamento original — descartar a
        folha de domínio inválida com um ``_logger.warning`` e seguir — produz
        o pior desfecho possível numa base contábil: um resultado *plausível e
        errado*. Pedir "títulos vencidos do fornecedor X" com o nome do campo
        trocado devolvia a carteira inteira, e o número virava frase numa
        conversa sem que nada tivesse falhado. Erro explícito custa uma
        chamada a mais; número errado custa uma decisão.
        """
        if parameters and 'estrito' in parameters:
            return bool(parameters['estrito'])
        param = self.env['ir.config_parameter'].sudo().get_param(
            'mcp_gateway.busca_estrita', 'True')
        return str(param).lower() not in ('false', '0', '')

    @api.model
    def _gz_safe_fields(self, model, requested=None, estrito=False):
        """Lista de campos seguros para ``.read()``.

        Args:
            model: recordset do modelo alvo (já vinculado ao usuário efetivo).
            requested: lista opcional de campos pedidos explicitamente pelo
                chamador. Quando informada, apenas campos existentes e legíveis
                são mantidos — o filtro de mixins não se aplica, pois a escolha
                foi deliberada.
            estrito: com campo inexistente na lista pedida, levanta ``UserError``
                dizendo qual é. Sem isso, o campo some do retorno sem aviso e
                quem lê conclui que ele está vazio na base.
        """
        if requested:
            desconhecidos = [f for f in requested if f not in model._fields]
            if desconhecidos and estrito:
                raise UserError(_(
                    'Campo(s) inexistente(s) em %(modelo)s: %(campos)s.\n\n'
                    'Use a ferramenta model_schema para ver os campos válidos '
                    'deste modelo antes de repetir a busca.'
                ) % {'modelo': model._name, 'campos': ', '.join(desconhecidos)})
            if desconhecidos:
                _logger.warning(
                    'search_records: campos ignorados em %s: %s',
                    model._name, ', '.join(desconhecidos))
            return [f for f in requested if f in model._fields]
        skip_prefixes = self._GZ_SKIP_FIELD_PREFIXES
        skip_names = self._GZ_SKIP_FIELD_NAMES
        return [
            name for name, field in model._fields.items()
            if field.type != 'binary'
            and name not in skip_names
            and not name.startswith(skip_prefixes)
        ]

    @api.model
    def _gz_caminho_invalido(self, model, caminho):
        """Primeiro segmento inválido de ``partner_id.country_id.code``.

        A versão anterior olhava só o primeiro segmento: ``partner_id`` era
        validado e ``partner_id.campo_que_nao_existe`` passava reto, para
        estourar depois dentro do ORM com uma mensagem sobre outra coisa.
        """
        atual = model
        partes = [p for p in str(caminho).split('.') if p]
        for i, parte in enumerate(partes):
            campo = atual._fields.get(parte)
            if campo is None:
                return '.'.join(partes[:i + 1])
            if i < len(partes) - 1:
                if not campo.comodel_name:
                    # Travessia sobre campo não-relacional: o nome existe,
                    # mas não dá para continuar por ele.
                    return '.'.join(partes[:i + 1])
                atual = self.env[campo.comodel_name]
        return None

    @api.model
    def _gz_avisos_de_dominio(self, domain, model):
        """Padrões que costumam significar outra coisa do que quem escreveu quis.

        Hoje só o caso do curinga, que é o mais caro: ``not like`` com um
        ``%`` no valor lê como "não contém", não como "não começa com" — o
        Odoo envolve o valor em ``%...%`` por conta própria. A diferença
        entre 19 e 612 registros não aparece como erro em lugar nenhum.
        """
        avisos = []
        for leaf in (domain or []):
            if not (isinstance(leaf, (list, tuple)) and len(leaf) == 3):
                continue
            campo, operador, valor = leaf
            if (str(operador).lower() in self._GZ_OPERADORES_CURINGA
                    and isinstance(valor, str) and '%' in valor):
                avisos.append(_(
                    "O operador '%(op)s' em '%(campo)s' envolve o valor em "
                    "%%...%% e testa 'contém', não 'começa com'. Para padrão "
                    "literal use '=like' (ou '=ilike')."
                ) % {'op': operador, 'campo': campo})
        return avisos

    @api.model
    def _gz_validar_domain(self, domain, model, estrito=False):
        """Valida o domínio antes de buscar.

        Não sobrescreve ``_sanitize_domain`` de propósito: aquele método é
        do upstream e sua assinatura está fixada por
        ``test_contrato_mcp.test_sanitize_domain_recebe_domain_e_model``.
        Trocá-la aqui faria o teste de contrato falhar por mudança *nossa*,
        justamente o sinal que ele existe para dar sobre mudança *deles*.
        """
        if not estrito:
            return self._sanitize_domain(domain, model)
        invalidas = []
        for leaf in (domain or []):
            if not (isinstance(leaf, (list, tuple)) and len(leaf) == 3):
                continue
            ruim = self._gz_caminho_invalido(model, leaf[0])
            if ruim:
                invalidas.append(ruim)
        if invalidas:
            raise UserError(_(
                'Domínio inválido para %(modelo)s. Campo(s) inexistente(s) '
                'ou travessia impossível: %(campos)s.\n\n'
                'Use model_schema para conferir os nomes técnicos.'
            ) % {'modelo': model._name, 'campos': ', '.join(invalidas)})
        return domain

    def _builtin_search_records(self, model, parameters):
        """Busca registros com projeção de campos, ordenação e paginação.

        Devolve um envelope, não uma lista crua. O motivo é a truncagem: com
        ``limit`` atingido, uma lista simples não tem como dizer que existe
        mais coisa, e quem recebe 200 de 1.093 contas conclui sobre "todas".
        O envelope carrega ``total``, ``truncado`` e ``proximo_offset`` —
        paginar deixa de depender de o chamador desconfiar.

        O escopo de empresa vai junto, sempre. Numa base multiempresa, um
        número sem a empresa ao lado é a primeira pergunta que sobra.
        """
        estrito = self._gz_modo_estrito(parameters)
        domain = self._gz_validar_domain(
            parameters.get('domain', []), model, estrito)
        avisos = self._gz_avisos_de_dominio(domain, model)
        escopo = self._gz_escopo_da_busca(model, parameters, avisos)

        if parameters.get('count_only'):
            # Aqui a contagem *é* a resposta, então vai sem teto.
            return dict(escopo, total=model.search_count(domain),
                        contagem=True, registros=[])

        fields_list = self._gz_safe_fields(
            model, parameters.get('fields'), estrito)
        limit = self._gz_inteiro(
            parameters.get('limit'), 'limit',
            padrao=self._GZ_LIMITE_PADRAO, minimo=1)
        limite_estourado = limit > self._GZ_LIMITE_MAXIMO
        limit = min(limit, self._GZ_LIMITE_MAXIMO)
        offset = self._gz_inteiro(parameters.get('offset'), 'offset')
        order = parameters.get('order') or None
        if offset:
            order = self._gz_order_estavel(order, model)

        records = model.search(domain, limit=limit, offset=offset, order=order)
        lidos = offset + len(records)
        # search_count só quando ele muda a resposta. Lote incompleto a
        # partir do offset significa que chegamos ao fim, e `offset + lidos`
        # já é o total exato — a consulta extra seria desperdício em toda
        # busca pequena, que é a maioria delas.
        #
        # A exceção é o lote VAZIO com offset > 0: aí `offset + 0` diria que
        # o conjunto tem o tamanho do offset, número que nunca foi medido.
        # Pedir offset=500 numa base de 40 registros reportava total=500.
        # Descoberto simulando a aritmética antes de subir.
        aproximado = False
        if len(records) == limit or (offset and not records):
            total = model.search_count(
                domain, limit=self._GZ_CONTAGEM_MAXIMA)
            aproximado = total >= self._GZ_CONTAGEM_MAXIMA
        else:
            total = lidos
        truncado = total > lidos

        resultado = dict(escopo, **{
            'total': total,
            'retornados': len(records),
            'offset': offset,
            'truncado': truncado,
            'registros': records.read(fields_list),
        })
        if aproximado:
            resultado['total_minimo'] = True
            avisos.append(_(
                'A contagem parou em %s. O conjunto é maior — refine o '
                'domínio em vez de paginar até o fim.'
            ) % self._GZ_CONTAGEM_MAXIMA)
        if parameters.get('fields'):
            resultado['campos'] = fields_list
        if parameters.get('incluir_arquivados'):
            resultado['inclui_arquivados'] = True
        if truncado:
            resultado['proximo_offset'] = lidos
            avisos.append(_(
                'Resultado parcial: %(vistos)s de %(total)s. Repita com '
                'offset=%(proximo)s para o restante, ou refine o domínio.'
            ) % {'vistos': lidos, 'total': total, 'proximo': lidos})
        if limite_estourado:
            avisos.append(_(
                'O limite pedido foi reduzido para %s, o teto por chamada.'
            ) % self._GZ_LIMITE_MAXIMO)
        if avisos:
            resultado['avisos'] = avisos
        return resultado

    def _gz_escopo_da_busca(self, model, parameters, avisos):
        """Bloco de identificação de empresa, no topo de toda busca.

        Ler de todas as empresas é intencional: o administrador analisa uma
        ou outra conforme a pergunta, e exigir o id em toda chamada seria
        atrito sem ganho. O que não pode acontecer é o número sair sem dizer
        de onde veio — "você tem R$ 340 mil a receber" somando matriz e três
        filiais parece resposta e não é.
        """
        escopo = {'modelo': model._name}
        if not self._gz_modelo_tem_empresa(model._name):
            return escopo
        empresas = self._gz_empresas_da_chamada()
        escopo.update({
            'empresa_ids': empresas.ids,
            'empresas': empresas.mapped('name'),
            'consolidado': len(empresas) > 1,
        })
        pediu = bool(parameters.get('company_id')
                     or parameters.get('company_ids'))
        if len(empresas) > 1 and not pediu:
            avisos.append(_(
                'Este resultado soma %(n)s empresas: %(lista)s. Se a '
                'pergunta era sobre uma delas, confirme qual antes de '
                'apresentar o número e repita com company_id.'
            ) % {'n': len(empresas),
                 'lista': ', '.join(empresas.mapped('name'))})
        return escopo

    # ------------------------------------------------------------------
    # agrupar_registros — o razão, o orçado x realizado e os gerenciais
    # ------------------------------------------------------------------
    # Metade dos relatórios gerenciais é um `GROUP BY`. Sem esta
    # ferramenta, "quanto gastei por conta no trimestre" obrigava a
    # trazer as linhas uma a uma e somar fora do Odoo — caro em contexto
    # e sujeito a truncagem no meio da soma, que produz total errado sem
    # aviso.
    #
    # **A API mudou entre versões e não dá para supor.** O Odoo 18
    # depreciou `read_group` em favor de `_read_group` (interno) e
    # `formatted_read_group` (público). Em vez de fixar uma e quebrar na
    # próxima atualização, tentamos em ordem de preferência e usamos a
    # primeira disponível — com o nome do método usado no retorno, para
    # que a resposta diga em que API ela se apoiou.
    _GZ_AGRUPAR_MAXIMO = 500

    _GZ_AGREGADOS = ("sum", "avg", "min", "max", "count")

    @gz_mcp_tool('agrupar_registros')
    def _gz_agrupar_registros(self, params):
        """Agrupa e soma registros — o GROUP BY do assistente."""
        nome = params.get('model')
        if not nome:
            raise UserError(_('Informe model.'))
        modelo = self._gz_env(nome, 'read')
        modelo = modelo.with_context(
            active_test=not params.get('incluir_arquivados'))

        estrito = self._gz_modo_estrito(params)
        dominio = self._gz_validar_domain(
            params.get('domain', []), modelo, estrito)
        avisos = self._gz_avisos_de_dominio(dominio, modelo)

        agrupar = params.get('groupby') or []
        if isinstance(agrupar, str):
            agrupar = [agrupar]
        if not agrupar:
            raise UserError(_(
                'Informe groupby — ao menos um campo pelo qual agrupar.\n\n'
                'Sem agrupamento, o que você quer é search_records com '
                'count_only.'))
        self._gz_conferir_campos(modelo, agrupar, estrito)

        agregados = self._gz_normalizar_agregados(
            params.get('aggregates'), modelo, estrito)
        limite = min(
            self._gz_inteiro(params.get('limit'), 'limit',
                             padrao=self._GZ_AGRUPAR_MAXIMO, minimo=1),
            self._GZ_AGRUPAR_MAXIMO)

        linhas, api_usada = self._gz_executar_agrupamento(
            modelo, dominio, agrupar, agregados, params.get('order'), limite)

        resultado = {
            'modelo': nome,
            'agrupado_por': agrupar,
            'agregados': agregados,
            'grupos': len(linhas),
            'linhas': linhas,
            'api': api_usada,
        }
        resultado.update(self._gz_escopo_da_busca(modelo, params, avisos))
        if len(linhas) >= limite:
            avisos.append(_(
                'Resultado no teto de %s grupos — pode haver mais. '
                'Refine o domínio ou agrupe por menos campos.') % limite)
        if avisos:
            resultado['avisos'] = avisos
        return resultado

    @api.model
    def _gz_conferir_campos(self, modelo, campos, estrito):
        """Campo de agrupamento inválido, com a mesma política da busca."""
        ruins = []
        for campo in campos:
            base = str(campo).split(':')[0]  # aceita 'date:month'
            if self._gz_caminho_invalido(modelo, base):
                ruins.append(campo)
        if ruins and estrito:
            raise UserError(_(
                'Campo(s) de agrupamento inexistente(s) em %(modelo)s: '
                '%(campos)s.\n\nUse model_schema para conferir.'
            ) % {'modelo': modelo._name, 'campos': ', '.join(ruins)})

    @api.model
    def _gz_normalizar_agregados(self, pedidos, modelo, estrito):
        """Valida a lista de agregados no formato ``campo:funcao``.

        ``__count`` é aceito sem campo — é a contagem do grupo, e o Odoo
        a trata como caso especial.
        """
        if not pedidos:
            return ['__count']
        if isinstance(pedidos, str):
            pedidos = [pedidos]
        saida = []
        for pedido in pedidos:
            texto = str(pedido).strip()
            if texto in ('__count', 'count'):
                saida.append('__count')
                continue
            if ':' not in texto:
                raise UserError(_(
                    "Agregado inválido: '%(a)s'.\n\nUse o formato "
                    "campo:funcao, por exemplo 'balance:sum'. Funções "
                    "aceitas: %(f)s. Para contar registros, '__count'."
                ) % {'a': texto, 'f': ', '.join(self._GZ_AGREGADOS)})
            campo, funcao = texto.split(':', 1)
            if funcao not in self._GZ_AGREGADOS:
                raise UserError(_(
                    "Função de agregação desconhecida: '%(f)s'. "
                    "Aceitas: %(lista)s."
                ) % {'f': funcao, 'lista': ', '.join(self._GZ_AGREGADOS)})
            if estrito and campo not in modelo._fields:
                raise UserError(_(
                    "Campo inexistente em %(m)s: '%(c)s'."
                ) % {'m': modelo._name, 'c': campo})
            saida.append(texto)
        return saida

    def _gz_executar_agrupamento(self, modelo, dominio, agrupar, agregados,
                                 order, limite):
        """Tenta as APIs de agrupamento em ordem de preferência.

        Devolve ``(linhas, nome_da_api)``. O nome vai no retorno para
        que, quando o resultado surpreender, dê para saber qual caminho
        foi usado sem abrir o código.
        """
        # 1. Odoo 18+: formatted_read_group é a API pública.
        if hasattr(modelo, 'formatted_read_group'):
            linhas = modelo.formatted_read_group(
                dominio, agrupar, agregados, order=order, limit=limite)
            return self._gz_limpar_grupos(linhas), 'formatted_read_group'

        # 2. _read_group existe desde a v17, com o mesmo contrato de
        #    agregados, mas devolve tuplas em vez de dicionários.
        if hasattr(modelo, '_read_group'):
            brutas = modelo._read_group(
                dominio, agrupar, agregados, order=order, limit=limite)
            chaves = list(agrupar) + list(agregados)
            linhas = [dict(zip(chaves, tupla)) for tupla in brutas]
            return self._gz_limpar_grupos(linhas), '_read_group'

        # 3. read_group, o caminho antigo. A sintaxe de agregado difere:
        #    ali é 'campo' na lista de fields, com o :sum implícito pelo
        #    group_operator do campo.
        campos = [a.split(':')[0] for a in agregados if a != '__count']
        linhas = modelo.read_group(
            dominio, campos, agrupar, limit=limite, orderby=order or False)
        return self._gz_limpar_grupos(linhas), 'read_group'

    @api.model
    def _gz_limpar_grupos(self, linhas):
        """Torna o retorno legível e serializável.

        Many2one vem como tupla ``(id, nome)`` em algumas APIs e como
        recordset em outras. Uniformizar aqui evita que o assistente
        precise saber qual versão do Odoo está do outro lado.
        """
        saida = []
        for linha in linhas:
            item = {}
            for chave, valor in (linha or {}).items():
                if chave.startswith('__') and chave != '__count':
                    continue  # __domain e afins não servem a quem lê
                if isinstance(valor, tuple) and len(valor) == 2:
                    item[chave] = {'id': valor[0], 'nome': valor[1]}
                elif hasattr(valor, '_name') and hasattr(valor, 'ids'):
                    item[chave] = ({'id': valor.id,
                                    'nome': valor.display_name}
                                   if valor else None)
                elif isinstance(valor, float):
                    item[chave] = round(valor, 2)
                else:
                    item[chave] = valor
            saida.append(item)
        return saida

    # ------------------------------------------------------------------
    # model_schema — introspecção
    # ------------------------------------------------------------------
    # Sem isto, descobrir que ``account.account`` tem ``gz_linha_dfc``, ou
    # quais valores ``account_type`` aceita, é tentativa e erro contra a base
    # real. Cada tentativa errada é uma gravação recusada — ou pior, aceita
    # com o valor errado.
    _GZ_SCHEMA_ATRIBUTOS = (
        'type', 'string', 'required', 'readonly', 'store',
        'relation', 'selection', 'help',
    )
    # Teto de campos por resposta. `account.move` tem centenas — devolver
    # todos, cada um com a selection resolvida, produziria um payload maior
    # que a busca que esta ferramenta existe para tornar barata. Foi o
    # defeito mais irônico da primeira versão.
    _GZ_SCHEMA_MAX_CAMPOS = 120

    @gz_mcp_tool('model_schema')
    def _gz_model_schema(self, params):
        """Descreve os campos de um modelo: tipo, obrigatoriedade e valores."""
        nome = params.get('model')
        if not nome:
            raise UserError(_('Informe model.'))
        modelo = self._gz_env(nome, 'read')

        pedidos = params.get('campos') or []
        if pedidos:
            faltando = [f for f in pedidos if f not in modelo._fields]
            if faltando:
                raise UserError(_(
                    'Campo(s) inexistente(s) em %(modelo)s: %(campos)s.'
                ) % {'modelo': nome, 'campos': ', '.join(faltando)})
        so_gravaveis = bool(params.get('so_gravaveis'))
        busca = (params.get('busca') or '').strip().lower()

        selecionados = []
        for fname, field in modelo._fields.items():
            if pedidos and fname not in pedidos:
                continue
            if so_gravaveis and (
                    field.readonly
                    or (field.compute and not field.inverse)):
                continue
            if busca and busca not in fname.lower() and busca not in (
                    str(field.string or '').lower()):
                continue
            selecionados.append((fname, field))

        # Ordem de relevância, para que o corte pelo teto preserve o que
        # importa: obrigatório primeiro, depois armazenado, depois o resto.
        # Cortar em ordem alfabética descartaria `account_type` e manteria
        # `activity_state`.
        selecionados.sort(key=lambda par: (
            not par[1].required, not par[1].store, par[0]))
        total_encontrados = len(selecionados)
        truncado = not pedidos and total_encontrados > self._GZ_SCHEMA_MAX_CAMPOS
        if truncado:
            selecionados = selecionados[:self._GZ_SCHEMA_MAX_CAMPOS]

        campos = {}
        for fname, field in selecionados:
            info = {'nome': fname}
            for attr in self._GZ_SCHEMA_ATRIBUTOS:
                valor = getattr(field, attr, None)
                if valor in (None, False, '') and attr != 'required':
                    continue
                if attr == 'selection':
                    info['selection'] = self._gz_selection_valores(
                        modelo, field)
                    continue
                info[attr] = valor
            if field.compute:
                info['computado'] = True
                info['gravavel'] = bool(
                    field.inverse
                    or (field.store and not field.readonly))
            campos[fname] = info

        resultado = {
            'modelo': nome,
            'descricao': modelo._description,
            'transitorio': bool(modelo._transient),
            'total_campos': total_encontrados,
            'retornados': len(campos),
            'campos': campos,
            'restricoes': self._gz_restricoes_do_modelo(modelo),
            'observacao': _(
                'Campo com "computado": true e "gravavel": false não aceita '
                'escrita direta — procure o campo de origem ou o método que '
                'o altera.'),
        }
        if truncado:
            resultado['truncado'] = True
            resultado['aviso'] = _(
                'Este modelo tem %(total)s campos; foram devolvidos os '
                '%(n)s mais relevantes (obrigatórios e armazenados '
                'primeiro). Use "busca", "campos" ou "so_gravaveis" para '
                'chegar ao que falta.'
            ) % {'total': total_encontrados, 'n': len(campos)}
        return resultado

    @api.model
    def _gz_selection_valores(self, modelo, field):
        """Valores aceitos por um campo selection, incluindo os dinâmicos.

        ``selection`` pode ser lista, nome de método ou callable — ler o
        atributo cru devolve o nome do método em metade dos casos, que é
        exatamente o campo onde mais se erra ao gravar (``account_type``).
        """
        try:
            opcoes = field.get_description(self.env).get('selection') or []
            return [{'valor': v, 'rotulo': r} for v, r in opcoes]
        except Exception:
            _logger.debug('model_schema: selection de %s.%s indisponível',
                          modelo._name, field.name, exc_info=True)
            return []

    @api.model
    def _gz_restricoes_do_modelo(self, modelo):
        """Restrições declaradas: SQL e ``@api.constrains``.

        Antecipar isto evita o pior modo de falha do lote: passar em 189
        registros e bater numa restrição no 190, com a transação inteira
        revertida e nenhuma pista sobre qual regra foi violada.
        """
        restricoes = []
        for constraint in getattr(modelo, '_sql_constraints', []) or []:
            try:
                nome, definicao, mensagem = constraint
            except (TypeError, ValueError):
                continue
            restricoes.append({'tipo': 'sql', 'nome': nome,
                               'definicao': definicao, 'mensagem': mensagem})
        # Odoo 19: as SQL constraints declarativas viraram models.Constraint,
        # expostas em _constraint_methods/_table_objects conforme a versão.
        # getattr defensivo porque o nome do atributo mudou entre 17 e 19 e
        # não vale derrubar a introspecção inteira por causa disso.
        for objeto in getattr(modelo, '_table_objects', ()) or ():
            definicao = getattr(objeto, 'definition', None)
            if not definicao:
                continue
            restricoes.append({
                'tipo': 'sql',
                'nome': getattr(objeto, 'name', ''),
                'definicao': str(definicao),
                'mensagem': str(getattr(objeto, 'message', '') or ''),
            })
        for metodo in getattr(modelo, '_constraint_methods', []) or []:
            restricoes.append({
                'tipo': 'python',
                'nome': getattr(metodo, '__name__', str(metodo)),
                'campos': list(getattr(metodo, '_constrains', ()) or ()),
                'mensagem': (getattr(metodo, '__doc__', '') or '').strip()[:200],
            })
        return restricoes
