# -*- coding: utf-8 -*-
"""MCP reconciliation tools answered by ``gzc.api`` (decisao_admin §2.1, §5 T16).

``gz_mcp`` is only the gateway. Its dispatch maps each tool name to a *method
name* of ``ai.tool`` (``ai_tool_core.gz_mcp_tool``); this bridge overrides
those methods with the SAME names, so the ``ai.tool`` records, xmlids and
schemas stay where they are and the bridge (loaded after ``gz_mcp``) wins.

Rules of every adapter here:

* ≤ 30 lines; converts the tool parameters into a ``gzc.api`` call and the
  answer back into the format the tool already returned (keys may be added,
  none removed — ``tests/test_contrato_mcp.py`` checks it against fixtures
  captured from the old tools);
* never calls the old engine of ``gz_mcp``/``gz_financeiro_br`` (arbiter,
  scoring, ``gz.conciliacao.memoria``/``decisao``, ``gz_calcular_sugestao``,
  ``action_gz_*``, old OFX parser). It may reuse *gateway* helpers of
  ``gz_mcp`` that hold no engine logic: the two-phase plan (``gz.mcp.plano``),
  approval limits (``_gz_verificar_alcada``), the model allow-list
  (``_check_model_access``), parameter parsing (``_gz_extrair_ofx``,
  ``_gz_linha_do_extrato``, ``_gz_normalizar_rateio``) and the plan phase of
  tools whose plan phase is pure gateway code (``super()``);
* writes always go through ``gzc.api`` with ``canal='mcp'`` where the API
  takes a channel — through :meth:`_gzcm_aplicar`, whose internal context is the
  only way the API accepts that channel (V28, audit B-4); the MCP plan token is
  the request key (``chave``).

Helpers use the ``_gzcm_`` prefix: ``gz_mcp_clinica`` already defines
``_gzc_*`` methods on ``ai.tool``.
"""
import base64
import uuid
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_conciliacao.services import canais

LINHA = 'account.bank.statement.line'
#: Display level of the new engine → band of the old queue.
FAIXA_DA_EXIBICAO = {'pronto': 'verde', 'confira': 'amarelo', 'atencao': 'amarelo', 'sem': 'cinza'}
#: Action of the new engine → action name the old tools returned.
ACAO_ANTIGA = {'casar': 'titulo', 'lancar': 'conta', 'transferir': 'transferencia',
               'intercompany': 'transferencia', 'nenhuma': 'nenhuma'}
#: Layer of the new engine → ``metodo.tipo`` of ``conciliar_aplicar``.
TIPO_DA_CAMADA = {'L3_regra': 'regra', 'L7_padrao': 'memoria'}
#: ``saldo().explicacao`` key → finding type of ``conciliacao_revisar``.
ACHADO_DA_EXPLICACAO = {'nao_conciliadas': 'nao_conciliado', 'sem_extrato': 'sem_extrato',
                        'duplicadas_suspeitas': 'duplicidade', 'fora_do_razao': 'fora_do_razao',
                        'nao_explicado': 'nao_explicado'}


class AiToolConciliacaoMcp(models.Model):
    _inherit = 'ai.tool'

    # ================================================================ helpers
    def _gzcm_api(self, operacao='read'):
        """``gzc.api`` as the MCP user; the gateway allow-list still gates the call."""
        self._check_model_access(LINHA, operacao)
        return self.env['gzc.api']

    def _gzcm_aplicar(self, linha_id, decisao, chave):
        """``gzc.api.aplicar`` in channel ``mcp``: the bridge's internal (non-JSON) context is
        what makes the API record that channel; any other caller gets ``ui`` or a refusal."""
        api = self._gzcm_api('update').with_context(**canais.contexto_mcp())
        return api.aplicar(linha_id, decisao, chave, canal='mcp')

    def _gzcm_plano(self):
        return self.env['gz.mcp.plano']

    def _gzcm_faixa(self, exibicao):
        return FAIXA_DA_EXIBICAO.get(exibicao or 'sem', 'cinza')

    def _gzcm_chave(self):
        return 'mcp-%s' % uuid.uuid4().hex

    def _gzcm_msg(self, erro):
        return str(erro.args[0] if erro.args else erro)

    def _gzcm_dominio_pendentes(self, journal_ids=None):
        dominio = [('company_id', 'in', self.env.companies.ids), ('gzc_estado', '=', 'pendente'),
                   ('amount', '!=', 0)]
        if journal_ids:
            dominio.append(('journal_id', 'in', list(journal_ids)))
        return dominio

    def _gzcm_exibicoes(self, journal_ids=None):
        """``{line_id: exibicao}`` of the pending lines (no suggestion → ``sem``)."""
        dominio = self._gzcm_dominio_pendentes(journal_ids)
        exibicoes = dict.fromkeys(self.env[LINHA].search(dominio).ids, 'sem')
        for sug in self.env['gzc.sugestao'].search_fetch(
                [('statement_line_id', 'in', list(exibicoes))], ['statement_line_id', 'exibicao']):
            exibicoes[sug.statement_line_id.id] = sug.exibicao
        return exibicoes

    def _gzcm_contagens(self, journal_ids=None):
        """Pending lines by old band and old action (``fila_conciliacao``)."""
        exibicoes = self._gzcm_exibicoes(journal_ids)
        por_faixa = {'verde': 0, 'amarelo': 0, 'cinza': 0}
        for exibicao in exibicoes.values():
            por_faixa[self._gzcm_faixa(exibicao)] += 1
        por_acao = dict.fromkeys(ACAO_ANTIGA.values(), 0)
        for sug in self.env['gzc.sugestao'].search_fetch(
                [('statement_line_id', 'in', list(exibicoes))], ['acao']):
            por_acao[ACAO_ANTIGA.get(sug.acao, 'nenhuma')] += 1
        por_acao['nenhuma'] = len(exibicoes) - sum(v for k, v in por_acao.items() if k != 'nenhuma')
        return por_faixa, por_acao

    def _gzcm_linhas_fila(self, itens):
        """Queue rows of ``gzc.api.fila`` in the old ``fila_conciliacao`` row format."""
        registros = {l.id: l for l in self.env[LINHA].browse([i['id'] for i in itens])}
        saida = []
        for item in itens:
            linha = registros[item['id']]
            saida.append({
                'id': item['id'], 'data': item['data'], 'diario': linha.journal_id.name,
                'empresa': linha.company_id.name,
                'contraparte': linha.partner_id.name or linha.partner_name or '',
                'descricao': (item['historico'] or '')[:70], 'valor': float(item['valor']),
                'faixa': self._gzcm_faixa(item['exibicao']), 'confianca': None,
                'acao': ACAO_ANTIGA.get((item.get('acao_principal') or {}).get('acao'), 'nenhuma'),
                'sugestao': (item.get('resumo') or '')[:160],
                'exibicao': item['exibicao'], 'estado': item['estado'], 'chips': item['chips'],
            })
        return saida

    def _gzcm_linha_do_plano(self, plano):
        linha = self.env[LINHA].browse(plano.gz_ids[:1]).exists()
        if not linha:
            plano.gz_marcar_falha('statement line gone')
            raise UserError(self.env._("The bank line no longer exists. Plan again."))
        return linha

    def _gzcm_decisao_lancar(self, linha, rateio, partner_id=None, descricao=''):
        """``decisao`` (§2.4) of ``acao='lancar'`` from the old split format."""
        return {'acao': 'lancar', 'partner_id': partner_id or None, 'rateio': [{
            'account_id': int(item['account_id']),
            'valor': round(abs(float(item.get('valor') or linha.amount)), 2),
            'partner_id': item.get('partner_id') or partner_id or None,
            'analytic_distribution': dict(item.get('analytic_distribution') or {}),
            'rotulo': item.get('descricao') or descricao or linha.payment_ref or '',
        } for item in rateio]}

    def _gzcm_diario_do_arquivo(self, conteudo):
        """Bank journal whose account number matches the file (single match), else ``None``."""
        from odoo.addons.gz_conciliacao.importacao import ofx as gzc_ofx
        from odoo.addons.gz_conciliacao.services.importador import conta_confere
        try:
            conta = gzc_ofx.parse_ofx(conteudo).conta
        except Exception:  # noqa: BLE001 — the preview reports the file error itself
            conta = ''
        diarios = self.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', 'in', self.env.companies.ids)])
        achados = diarios.filtered(
            lambda j: conta and conta_confere(conta, j.bank_account_id.acc_number))
        if len(achados) == 1:
            return achados.id
        raise UserError(self.env._(
            "Bank journal not identified from the file account (%(conta)s). Inform journal_id. "
            "Available: %(lista)s", conta=conta or '?',
            lista=', '.join('%s (id %s)' % (j.name, j.id) for j in diarios) or '-'))

    def _gzcm_previa(self, params):
        """``gzc.api.importar_previa`` for the OFX given in the tool parameters."""
        conteudo = self._gz_extrair_ofx(params)
        if isinstance(conteudo, str):
            conteudo = conteudo.encode('utf-8')
        journal_id = int(params['journal_id']) if params.get('journal_id') \
            else self._gzcm_diario_do_arquivo(conteudo)
        previa = self._gzcm_api().importar_previa(
            journal_id, params.get('nome_arquivo') or 'extrato.ofx',
            base64.b64encode(conteudo).decode())
        return previa, journal_id

    def _gzcm_transacao(self, t):
        """Preview transaction → old ``ofx_analisar`` transaction format."""
        return dict(t, descricao=t.get('historico') or '', id_unico=t.get('fitid') or '',
                    natureza='credito' if (t.get('valor') or 0) >= 0 else 'debito',
                    contraparte='', memo='', tipo='')

    def _gzcm_alertas(self, previa):
        return [e['mensagem'] for e in previa.get('erros') or []] + \
            [a['mensagem'] for a in previa.get('avisos') or []]

    # ========================================================== queue / state
    def _gz_fila_conciliacao(self, params):
        """fila_conciliacao → ``gzc.api.fila`` (tab Pendentes; Prontos for ``faixa=verde``)."""
        faixa = params.get('faixa')
        limite = max(int(params.get('limite') or 20), 1)
        filtros = {'aba': 'prontos' if faixa == 'verde' else 'pendentes'}
        if params.get('journal_id'):
            filtros['journal_ids'] = [int(params['journal_id'])]
        pagina = self._gzcm_api().fila(filtros, 0, 200 if faixa in ('amarelo', 'cinza') else limite)
        itens = [i for i in pagina['linhas']
                 if not faixa or self._gzcm_faixa(i['exibicao']) == faixa]
        por_faixa, por_acao = self._gzcm_contagens(filtros.get('journal_ids'))
        total = por_faixa.get(faixa, 0) if faixa else pagina['total']
        return {
            'pendentes': total,
            'por_faixa': por_faixa,
            'por_acao': por_acao,
            'prontas_para_aceitar': pagina['contadores'].get('prontos', 0),
            'linhas': self._gzcm_linhas_fila(itens[:limite]),
            'truncado': total > limite,
            'contadores': pagina['contadores'],
            'saldo': pagina['saldo'],
            'config_pendente': pagina['config_pendente'],
            **self._gz_bloco_empresas(),
        }

    def _gz_sugestoes_recalcular(self, params):
        """sugestoes_recalcular → ``gzc.api.recalcular`` (deterministic engine, all pending)."""
        api = self._gzcm_api('update')
        journal_id = int(params['journal_id']) if params.get('journal_id') else None
        antes = self._gzcm_exibicoes([journal_id] if journal_id else None)
        resumo = api.recalcular(journal_id=journal_id) if journal_id else api.recalcular()
        depois = self._gzcm_exibicoes([journal_id] if journal_id else None)
        mudaram = [i for i, e in depois.items()
                   if self._gzcm_faixa(e) != self._gzcm_faixa(antes.get(i))]
        return {
            'sucesso': True,
            'recalculadas': resumo['linhas'],
            'mudaram_de_faixa': len(mudaram),
            'agora_verdes': sum(1 for e in depois.values() if e == 'pronto'),
            'sugestoes': resumo['n'],
            'empresas_lote_grande': resumo['empresas_lote_grande'],
            **self._gz_bloco_empresas(),
        }

    def _gz_aceitar_verdes(self, params):
        """aceitar_verdes → ``gzc.api.aplicar_lote`` of the Ready lines (MCP token = ``chave``)."""
        if params.get('token'):
            return self._gzcm_aceitar_aplicar(params['token'])
        filtros = {'aba': 'prontos'}
        if params.get('journal_id'):
            filtros['journal_ids'] = [int(params['journal_id'])]
        maximo = min(self.env.companies.mapped('gzc_lote_max') or [200]) or 200
        itens = self._gzcm_api('update').fila(filtros, 0, min(maximo, 200))['linhas']
        if not itens:
            return {'sucesso': True, 'conciliadas': 0,
                    'aviso': self.env._("No Ready (green) line to accept.")}
        plano = self._gzcm_plano().gz_criar(
            operacao='conciliar', modelo=LINHA, res_ids=[i['id'] for i in itens],
            valores={'acao': 'aplicar_lote'},
            resumo=self.env._("Accept %(n)s Ready line(s)", n=len(itens)))
        return {
            'plano': True, 'afetados': len(itens), 'token': plano.token,
            'nada_foi_gravado': True,
            'amostra': [{'id': i['id'], 'descricao': (i['historico'] or '')[:50],
                         'valor': float(i['valor']), 'confianca': None,
                         'sugestao': (i.get('resumo') or '')[:90]} for i in itens[:10]],
            **self._gz_bloco_empresas(),
        }

    def _gzcm_aceitar_aplicar(self, token):
        plano = self._gzcm_plano().gz_resgatar(token, operacao='conciliar', modelo=LINHA)
        resultado = self._gzcm_api('update').aplicar_lote(plano.gz_ids, token)
        plano.gz_marcar_aplicado({'linhas': resultado['feitas']})
        saida = {
            'sucesso': True,
            'conciliadas': len(resultado['feitas']),
            'fora_do_plano_ignoradas': len(resultado['puladas']),
            'mensagem': self.env._("%(feitas)s line(s) reconciled, %(puladas)s skipped.",
                                   feitas=len(resultado['feitas']),
                                   puladas=len(resultado['puladas'])),
            'lote_id': resultado['lote_id'], 'feitas': resultado['feitas'],
            'puladas': resultado['puladas'],
            **self._gz_bloco_empresas(),
        }
        if not resultado['feitas']:
            saida['aviso'] = self.env._("No planned line could be confirmed. Nothing was posted.")
        return saida

    # ============================================================ bulk coding
    def _gz_classificar_massa(self, params):
        """classificar_massa → one ``gzc.api.aplicar`` (``lancar``, canal ``mcp``) per line."""
        token = params.get('token')
        if not token:
            return super()._gz_classificar_massa(params)  # plan phase: pure gateway code
        plano = self._gzcm_plano().gz_resgatar(token, operacao='classificar', modelo=LINHA)
        itens = plano.gz_valores.get('linhas') or []
        enviados = sorted(int(i['statement_line_id']) for i in params.get('linhas') or itens)
        if enviados != sorted(plano.gz_ids):
            raise UserError(self.env._(
                "The lines sent are not the planned ones. Plan again with the list to post."))
        self._gzcm_api('update')
        feitas, puladas = [], []
        for item in itens:
            linha = self.env[LINHA].browse(int(item['statement_line_id']))
            analitico = {str(item['analytic_id']): 100.0} if item.get('analytic_id') else {}
            decisao = self._gzcm_decisao_lancar(linha, [dict(
                item, valor=abs(linha.amount), analytic_distribution=analitico)],
                item.get('partner_id'))
            try:
                with self.env.cr.savepoint():
                    self._gzcm_aplicar(linha.id, decisao, token)
                feitas.append(linha.id)
            except UserError as erro:
                puladas.append({'id': linha.id, 'motivo': self._gzcm_msg(erro)})
        plano.gz_marcar_aplicado({'linhas': feitas})
        return {'sucesso': not puladas, 'feitas': feitas, 'puladas': puladas,
                'mensagem': self.env._("%(feitas)s line(s) posted, %(puladas)s skipped.",
                                       feitas=len(feitas), puladas=len(puladas)),
                **self._gz_bloco_empresas()}

    # ================================================================ imports
    def _gz_extratos_importados(self, params):
        """extratos_importados → ``gzc.importacao`` of the owner module (read, user rights)."""
        self._gzcm_api()
        dominio = [('company_id', 'in', self.env.companies.ids), ('estado', '=', 'importada')]
        if params.get('journal_id'):
            dominio.append(('journal_id', '=', int(params['journal_id'])))
        regs = self.env['gzc.importacao'].search(dominio, limit=int(params.get('limite') or 20))
        saida = []
        for r in regs:
            conciliadas = len(r.linha_ids.filtered('is_reconciled'))
            saida.append({
                'id': r.id, 'arquivo': r.nome_arquivo, 'diario': r.journal_id.name,
                'empresa': r.company_id.name,
                'periodo': '%s a %s' % (r.data_inicio or '?', r.data_fim or '?'),
                'saldo_no_extrato': r.saldo_final_arquivo, 'linhas': r.n_linhas,
                'conciliadas': conciliadas, 'pendentes': r.n_linhas - conciliadas,
                'puladas_duplicadas': r.n_dup_fitid + r.n_dup_chave,
                'importado_em': str(r.create_date), 'por': r.user_id.name,
                'formato': r.formato, 'statement_id': r.statement_id.id,
            })
        return {'importacoes': saida, **self._gz_bloco_empresas()}

    def _gz_importacao_desfazer(self, params):
        """importacao_desfazer → ``gzc.api.desfazer_importacao`` (two phases, token = ``chave``)."""
        api, Plano = self._gzcm_api('unlink'), self._gzcm_plano()
        if params.get('token'):
            plano = Plano.gz_resgatar(params['token'], operacao='desfazer_importacao',
                                      modelo='gzc.importacao')
            if params.get('importacao_id') and [int(params['importacao_id'])] != plano.gz_ids:
                raise UserError(self.env._("This token belongs to another import. Plan again."))
            imp = self.env['gzc.importacao'].browse(plano.gz_ids[:1])
            n = imp.n_linhas
            resultado = api.desfazer_importacao(imp.id, params['token'])
            plano.gz_marcar_aplicado({'linhas_apagadas': n})
            return {'sucesso': bool(resultado.get('ok')), 'linhas_apagadas': n,
                    'mensagem': resultado.get('mensagem') or '',
                    'repetida': bool(resultado.get('repetida')), **self._gz_bloco_empresas()}
        if not params.get('importacao_id'):
            raise UserError(self.env._("Inform importacao_id (see extratos_importados)."))
        imp = self.env['gzc.importacao'].browse(int(params['importacao_id'])).exists()
        if not imp or imp.estado != 'importada':
            raise UserError(self.env._("Import not found (or already undone). See extratos_importados."))
        if imp.linha_ids.filtered('is_reconciled'):
            raise UserError(self.env._("This import has reconciled lines. Undo those reconciliations first."))
        plano = Plano.gz_criar(operacao='desfazer_importacao', modelo='gzc.importacao',
                               res_ids=imp.ids, valores={'linhas_a_apagar': imp.n_linhas},
                               resumo=self.env._("Delete %(n)s line(s) of import %(arq)s",
                                                 n=imp.n_linhas, arq=imp.nome_arquivo))
        return {'plano': True, 'afetados': imp.n_linhas, 'token': plano.token,
                'nada_foi_gravado': True, 'arquivo': imp.nome_arquivo,
                **self._gz_bloco_empresas()}

    def _gz_ofx_analisar(self, params):
        """ofx_analisar → ``gzc.api.importar_previa`` (nothing posted; temporary file = token)."""
        previa, journal_id = self._gzcm_previa(params)
        n = previa['n']
        return {
            'conta': {'banco': previa['banco'], 'agencia': previa['agencia'],
                      'numero': previa['conta_arquivo'], 'moeda': previa['moeda']},
            'periodo': {'inicio': previa['periodo']['de'], 'fim': previa['periodo']['ate']},
            'saldo_final_extrato': previa['saldo_final'],
            'totais': dict(previa['totais_novas'], quantidade=n['novas']),
            'diario': {'id': journal_id, 'nome': previa['diario']['nome'], 'encontrado': True,
                       'casado_por': 'journal_id' if params.get('journal_id') else 'conta',
                       'aviso': ''},
            'transacoes_novas': n['novas'],
            'transacoes_duplicadas': n['dup_fitid'] + n['dup_chave'],
            'duplicadas': previa['duplicadas'][:20],
            'transacoes': [self._gzcm_transacao(t) for t in previa['novas']],
            'alertas': self._gzcm_alertas(previa),
            'proximo_passo': self.env._(
                "Review. To import, call ofx_importar with the same file (and journal_id)."),
            'token_previa': previa['token'], 'saldo_confere': previa['saldo_confere'],
            'conta_confere': previa['conta_confere'], 'lacuna': previa['lacuna'],
            'ja_importado': previa['ja_importado'],
        }

    def _gz_ofx_importar(self, params):
        """ofx_importar → ``gzc.api.importar_previa`` + ``gzc.api.importar`` (token = ``chave``)."""
        previa, journal_id = self._gzcm_previa(params)
        resposta = {'diario': {'id': journal_id, 'nome': previa['diario']['nome']},
                    'sugestoes_calculadas': 0, 'proximo_passo': self.env._(
                        "Use fila_conciliacao / conciliar_sugerir: suggestions are being "
                        "calculated in the background.")}
        if not previa['token']:
            return dict(resposta, sucesso=False, linhas_criadas=0, linhas_criadas_ids=[],
                        linhas_puladas_duplicadas=previa['n']['dup_fitid'] + previa['n']['dup_chave'],
                        erros=self._gzcm_alertas(previa), linhas=[])
        resultado = self._gzcm_api('create').importar(previa['token'], chave=previa['token'])
        linhas = self.env['gzc.importacao'].browse(resultado['importacao_id']).linha_ids
        return dict(
            resposta, sucesso=True, linhas_criadas=resultado['n_novas'],
            linhas_criadas_ids=linhas.ids,
            linhas_puladas_duplicadas=resultado['n_dup_fitid'] + resultado['n_dup_chave'],
            erros=[], importacao_id=resultado['importacao_id'],
            statement_id=resultado['statement_id'], saldo_confere=resultado['saldo_confere'],
            sugestoes_agendadas=resultado['cron_disparado'],
            linhas=[{'id': l.id, 'data': str(l.date), 'descricao': l.payment_ref,
                     'valor': float(l.amount)} for l in linhas[:50]])

    # ============================================================ match / undo
    def _gzcm_candidato(self, cand, valor_linha, tolerancia, motivos, sugerido):
        """Open item (``apresentacao.item`` shape) → old ``conciliar_sugerir`` suggestion."""
        diferenca = round(valor_linha - cand['em_aberto'], 2)
        aml = self.env['account.move.line'].browse(cand['aml_id'])
        return {
            'move_line_id': cand['aml_id'], 'move_id': aml.move_id.id,
            'documento': aml.move_id.name or cand['documento'], 'referencia': aml.move_id.ref or '',
            'parceiro': cand['parceiro'], 'vencimento': cand['vencimento'] or '',
            'valor_aberto': cand['em_aberto'], 'diferenca': diferenca, 'pontuacao': None,
            'razoes': motivos, 'casamento_exato': abs(diferenca) <= tolerancia,
            'sugerido': sugerido, 'reservado_por': cand.get('reservado_por'),
        }

    def _gzcm_propostas(self, det, valor_linha, tolerancia):
        """Open items the ENGINE proposes (main proposal first, then alternatives)."""
        sug, vistos, saida = det['sugestao'], set(), []
        blocos = [((sug.get('alvo') or {}).get('itens') or [], sug['motivos'], True)] + [
            (((alt.get('alvo') or {}).get('itens') or []), [alt.get('rotulo') or ''], False)
            for alt in det['alternativas']]
        for itens, motivos, principal in blocos:
            for item in itens:
                if item['aml_id'] not in vistos:
                    vistos.add(item['aml_id'])
                    saida.append(self._gzcm_candidato(item, valor_linha, tolerancia, motivos,
                                                      principal))
        return saida

    def _gzcm_blocos_motor(self, linha, sug):
        """``regra_configurada`` / ``memoria`` blocks of the old answer, from the proposal."""
        tipo, gzc_sug = TIPO_DA_CAMADA.get(sug['camada']), linha.gzc_sugestao_id
        rateio = (sug.get('alvo') or {}).get('rateio') or [{}]
        conta = self.env['account.account'].browse(rateio[0].get('account_id') or [])
        base = dict(sug, conta_id=conta.id or False,
                    conta='%s %s' % (conta.code or '', conta.name or '') if conta else '',
                    orientacao='; '.join(sug['motivos']))
        regra = dict(base, id=gzc_sug.regra_id.id, nome=gzc_sug.regra_id.name or '',
                     orientacao='%s: %s' % (gzc_sug.regra_id.name or '', base['orientacao']))
        memoria = dict(base, id=gzc_sug.padrao_id.id, assinatura=gzc_sug.padrao_id.chave or '',
                       ocorrencias=gzc_sug.padrao_id.n_pos, parceiro_id=rateio[0].get(
                           'partner_id') or False, valor_medio=None)
        return (regra if tipo == 'regra' else {}), (memoria if tipo == 'memoria' else {})

    def _gz_conciliar_sugerir(self, params):
        """conciliar_sugerir → ``gzc.api.detalhe`` + ``gzc.api.buscar_candidatos`` (read only)."""
        if not params.get('statement_line_id'):
            raise UserError(self.env._("Inform statement_line_id."))
        api, linha_id = self._gzcm_api(), int(params['statement_line_id'])
        det, cand = api.detalhe(linha_id), api.buscar_candidatos(linha_id, limit=10)
        cab, sug, tol = det['linha'], det['sugestao'], float(params.get('tolerancia') or 0.02)
        linha, receb = self.env[LINHA].browse(linha_id), cab['valor'] > 0
        sugestoes = self._gzcm_propostas(det, abs(cab['valor']), tol)
        regra, memoria = self._gzcm_blocos_motor(linha, sug)
        return {
            'regra_configurada': regra, 'memoria': memoria,
            'linha_extrato': {'id': cab['id'], 'data': cab['data'], 'descricao': cab['historico'],
                              'valor': float(cab['valor']),
                              'natureza': 'recebimento' if receb else 'pagamento',
                              'parceiro': linha.partner_id.display_name or '(não identificado)'},
            'buscou_por': 'contas a receber' if receb else 'contas a pagar',
            'candidatos_avaliados': cand['total'], 'sugestoes': sugestoes,
            'candidatos': [self._gzcm_candidato(c, abs(cab['valor']), tol, [], False)
                           for c in cand['candidatos']],
            'notas_pendentes': self._gz_parcelas_que_casam(
                linha, receb, tol, int(params.get('janela_dias') or 90)),
            'observacao': self.env._("Use conciliar_aplicar with the chosen move_line_id.")
            if sugestoes else self.env._("No proposal from the engine: see 'candidatos'."),
            'sugestao': sug, 'alternativas': det['alternativas'],
            'acoes_permitidas': det['acoes_permitidas'],
        }

    def _gzcm_decisao_casar(self, linha_id, aml_ids, confirmar_parcial):
        """``decisao`` ``casar``; takes the suggestion's difference mode when it is the same match."""
        sug = self._gzcm_api().detalhe(linha_id)['sugestao']
        alvo = sug.get('alvo') or {}
        decisao = {'acao': 'casar', 'aml_ids': aml_ids, 'justificativa': 'MCP'}
        if sug['acao'] == 'casar' and sorted(alvo.get('aml_ids') or []) == sorted(aml_ids):
            decisao.update(valores=alvo.get('valores') or {}, sugestao_impressao=sug['impressao'],
                           linhas_irmas=alvo.get('linhas_irmas') or [],
                           partner_id=alvo.get('partner_id') or None)
            dif = sug.get('diferenca') or {}
            if dif.get('modo'):
                decisao['diferenca'] = {'modo': dif['modo'], 'account_id': dif.get('account_id')}
        if confirmar_parcial and not decisao.get('diferenca'):
            decisao['diferenca'] = {'modo': 'parcial', 'account_id': None}
        return decisao, sug

    def _gz_conciliar_aplicar(self, params):
        """conciliar_aplicar → ``gzc.api.aplicar`` (``casar``, canal ``mcp``)."""
        aml_ids = [int(i) for i in params.get('move_line_ids') or (
            [params['move_line_id']] if params.get('move_line_id') else [])]
        if not params.get('statement_line_id') or not aml_ids:
            raise UserError(self.env._("Inform statement_line_id and move_line_id (or move_line_ids)."))
        linha = self._gz_linha_do_extrato(params)
        decisao, sug = self._gzcm_decisao_casar(linha.id, aml_ids, params.get('confirmar_parcial'))
        rotulo = self.env._("Reconciliation of bank line \"%s\"", linha.payment_ref or linha.id)
        self._gz_verificar_alcada(abs(linha.amount), rotulo, documento=linha.move_id or linha)
        res = self._gzcm_aplicar(linha.id, decisao, self._gzcm_chave())
        titulos = self.env['account.move.line'].browse(aml_ids)
        titulos.invalidate_recordset(['amount_residual', 'reconciled'])
        tipo = TIPO_DA_CAMADA.get(sug['camada'], 'sugestao') \
            if decisao.get('sugestao_impressao') else 'manual'
        return {
            'sucesso': bool(res['ok']), 'linha_extrato': linha.id,
            'metodo': {'tipo': tipo, 'rotulo': sug['camada'] if tipo != 'manual' else 'manual',
                       'explicacao': '; '.join(sug['motivos']) if tipo != 'manual' else ''},
            'decisao_registrada': {'id': res['decisao_id'], 'origem': 'mcp',
                                   'sugestao_aceita': tipo != 'manual',
                                   'corrigida': tipo == 'manual' and sug['acao'] != 'nenhuma'},
            'memoria_registrada': dict.fromkeys(('assinatura', 'ocorrencias', 'confiavel')),
            'titulos_conciliados': [{'move_line_id': t.id, 'documento': t.move_id.name,
                                     'saldo_restante': float(t.amount_residual),
                                     'quitado': t.reconciled} for t in titulos],
            'move_id': res['move_id'], 'mensagem': res['mensagem'],
            'proxima_linha_id': res['proxima_linha_id'], 'repetida': res['repetida'],
        }

    def _gz_desconciliar_linhas(self, params):
        """desconciliar_linhas: bank lines of the group are undone by ``gzc.api.desfazer`` first
        (trail + unlearning); the rest of the group keeps the gateway's own path (``super``)."""
        if not params.get('token'):
            return super()._gz_desconciliar_linhas(params)  # plan phase: pure gateway code
        plano = self._gzcm_plano().sudo().search([('token', '=', params['token'])], limit=1)
        linhas = self.env['account.move.line'].browse(plano.gz_ids).exists() \
            .move_id.statement_line_id if plano else self.env[LINHA]
        desfeitas = []
        if linhas:
            # Owner's decision 15/12: total undo — a corrected line goes back to Pending with
            # its matching, never "previous version" while the gateway unmatches the bill.
            res = self._gzcm_api('update').desfazer(
                linhas.ids, params.get('motivo') or 'MCP desconciliar_linhas', params['token'],
                total=True)
            if res['recusadas']:
                raise UserError('\n'.join('%s: %s' % (r['id'], r['motivo'])
                                          for r in res['recusadas']))
            desfeitas = res['feitas']
        resultado = super()._gz_desconciliar_linhas(params)
        resultado['linhas_extrato_desfeitas'] = desfeitas
        return resultado

    # ================================================================ metrics
    def _gz_conciliacao_desempenho(self, params):
        """conciliacao_desempenho → ``gzc.api.metricas`` (period = last ``dias`` days)."""
        dias = int(params.get('dias') or 90)
        hoje = fields.Date.context_today(self)
        m = self._gzcm_api().metricas(self.env.companies.ids, {
            'de': fields.Date.to_string(hoje - timedelta(days=dias)),
            'ate': fields.Date.to_string(hoje)})
        c = m['contagens']
        return {
            'sucesso': True, **self._gz_bloco_empresas(), 'periodo_dias': dias,
            'desempenho': {
                'total': c['decisoes'], 'com_sugestao': c['verde'] + c['confira'],
                'aceitas': c['aceitas'], 'corrigidas': None, 'taxa': m['um_clique'],
                'observacao': self.env._(
                    "taxa = decisions accepted in one click (%). See precisao_verde/"
                    "precisao_confira for how often Ready/Check suggestions were right."),
                **m},
            'onde_erra': {'periodo_dias': dias, 'total_corrigidas': None, 'padroes': [],
                          'orientacao': self.env._(
                              "Replaced by the 'To review' tab of the reconciliation screen "
                              "(Manager): every corrected Ready suggestion goes there.")},
        }

    def _gz_auto_match_rate(self, params):
        """auto_match_rate → ``gzc.api.metricas`` month by month."""
        meses = max(int(params.get('meses') or 6), 1)
        api, inicio = self._gzcm_api(), fields.Date.context_today(self).replace(day=1)
        serie, total, auto = [], 0, 0
        for i in reversed(range(meses)):
            de = inicio - relativedelta(months=i)
            c = api.metricas(self.env.companies.ids, {
                'de': fields.Date.to_string(de),
                'ate': fields.Date.to_string(de + relativedelta(months=1, days=-1))})['contagens']
            if not c['decisoes']:
                continue
            total, auto = total + c['decisoes'], auto + c['aceitas']
            serie.append({'mes': fields.Date.to_string(de)[:7], 'total': c['decisoes'],
                          'sem_toque_humano': c['aceitas'],
                          'taxa': round(100.0 * c['aceitas'] / c['decisoes'], 1),
                          'sugestao_ajustada': None,
                          'resolvida_a_mao': c['decisoes'] - c['aceitas'],
                          'automaticas': c['automaticas']})
        return {
            'periodo_meses': meses,
            'taxa_geral': round(100.0 * auto / total, 1) if total else 0.0,
            'por_mes': serie,
            'leitura': self.env._(
                "sem_toque_humano = suggestion accepted as proposed (one click, batch or "
                "automatic). The trend across months matters more than one month."),
            'journal_id_ignorado': bool(params.get('journal_id')),
            **self._gz_bloco_empresas(),
        }

    def _gz_conciliacao_memoria(self, params):
        """conciliacao_memoria → ``gzc.api.padroes`` (consultar) / ``reconstruir_aprendizado``."""
        api = self._gzcm_api()
        if (params.get('acao') or 'consultar').lower() == 'aprender':
            res = api.reconstruir_aprendizado(self.env.companies.ids)
            return {'sucesso': True, 'agendadas': res['agendadas'],
                    **dict.fromkeys(('linhas_analisadas', 'criadas', 'reforcadas', 'ignoradas')),
                    'observacao': self.env._(
                "Learning rebuild queued (runs in the background over 12 months of decisions). "
                "Nothing was changed in the accounting.")}
        filtros = {'company_ids': self.env.companies.ids, 'busca': params.get('descricao') or ''}
        res = api.padroes(filtros, 0, int(params.get('limite') or 30))
        return {
            'sucesso': True, 'total': res['total'],
            'padroes': [{'id': p['id'], 'assinatura': p['chave'], 'exemplo': p['chave'],
                         'conta': (p['conta'] or {}).get('nome', ''),
                         'conta_id': (p['conta'] or {}).get('id', False),
                         'parceiro': (p['parceiro'] or {}).get('nome', ''),
                         'ocorrencias': p['n_pos'], 'valor_medio': None,
                         'ultima_vez': p['ultima_vez'] or '', 'origem': p['tipo'],
                         'n_neg': p['n_neg'], 'predominancia': p['predominancia'],
                         'estado': p['estado']} for p in res['padroes']],
            'observacao': self.env._(
                "Learned patterns (gzc.padrao), not rules. They rank suggestions; "
                "reconciling still needs a confirmation."),
        }

    # ================================================================ review
    def _gzcm_achados(self, previa, saldo):
        achados = [{'tipo': 'falta_lancar', 'gravidade': 'alta',
                    'titulo': self.env._("In the statement, not in the system"),
                    'data': t['data'], 'descricao': t.get('historico') or '',
                    'valor': t['valor'], 'hipotese': '', 'acao': self.env._(
                        "Import the statement (ofx_importar) and reconcile it.")}
                   for t in previa['novas']]
        for chave, tipo in ACHADO_DA_EXPLICACAO.items():
            valor = (saldo.get('explicacao') or {}).get(chave) or 0.0
            if abs(valor) >= 0.01:
                achados.append({'tipo': tipo, 'gravidade': 'media', 'titulo': chave,
                                'data': saldo.get('data_saldo'), 'descricao': chave,
                                'valor': valor, 'hipotese': '',
                                'quantidade': (saldo.get('contagens') or {}).get(chave),
                                'acao': self.env._("Open the reconciliation screen balance report.")})
        return sorted(achados, key=lambda a: -abs(a.get('valor') or 0))

    def _gz_conciliacao_revisar(self, params):
        """conciliacao_revisar → ``gzc.api.importar_previa`` + ``gzc.api.saldo`` (diagnosis only)."""
        previa, journal_id = self._gzcm_previa(params)
        saldo = self._gzcm_api().saldo(journal_id, previa['periodo']['ate'])
        banco = previa['saldo_final'] if previa['saldo_final'] is not None else saldo['banco']
        diferenca = round((banco or 0.0) - (saldo['sistema'] or 0.0), 2)
        saldos = {'banco': banco, 'contabil': saldo['sistema'], 'diferenca': diferenca,
                  'fecha': abs(diferenca) < 0.01, 'data_referencia': previa['periodo']['ate']}
        achados = self._gzcm_achados(previa, saldo)
        return {
            'sucesso': True, **self._gz_bloco_empresas(),
            'extrato': {'banco': previa['banco'], 'conta': previa['conta_arquivo'],
                        'periodo': '%s a %s' % (previa['periodo']['de'], previa['periodo']['ate']),
                        'transacoes': previa['n']['arquivo'], 'saldo_final': previa['saldo_final']},
            'diario': previa['diario']['nome'],
            'saldos': saldos,
            'achados': achados,
            'resumo': self.env._(
                "Statement %(banco)s × ledger %(contabil)s on %(data)s: difference %(dif)s; "
                "%(n)s finding(s).", banco=banco, contabil=saldo['sistema'],
                data=saldos['data_referencia'], dif=diferenca, n=len(achados)),
            'observacao': self.env._("This review changes nothing."),
            'saldo_sistema': saldo,
        }

    # ========================================================= statement flow
    def _gz_extrato_lancar(self, params):
        """extrato_lancar → ``gzc.api.simular`` (plan) / ``gzc.api.aplicar`` ``lancar`` (token)."""
        if params.get('token'):
            return self._gzcm_lancar_aplicar(params['token'])
        linha = self._gz_linha_do_extrato(params)
        det = self._gzcm_api('update').detalhe(linha.id)
        if 'lancar' not in det['acoes_permitidas']:
            raise UserError(self.env._(
                "The line '%s' has nothing pending (already reconciled or locked period).",
                linha.payment_ref or linha.id))
        rateio = self._gz_normalizar_rateio(params, abs(linha.amount))
        plano = self._gzcm_plano().gz_criar(
            operacao='extrato_lancar', modelo=LINHA, res_ids=[linha.id],
            valores={'rateio': rateio, 'partner_id': params.get('partner_id'),
                     'descricao': params.get('descricao') or ''},
            resumo=self.env._("post bank line %s", linha.id))
        resultado = {
            'plano': True, 'statement_line_id': linha.id, 'data': str(linha.date),
            'descricao_extrato': linha.payment_ref or '', 'valor': round(abs(linha.amount), 2),
            'sentido': 'entrada' if linha.amount > 0 else 'saída', 'diario': linha.journal_id.name,
            'lancamento': rateio or None, 'token': plano.token, 'expira_em': plano.expira_em,
            'nada_foi_gravado': True, 'explicacao': self.env._(
                "The counterpart replaces the suspense line inside the statement entry: no "
                "new journal entry."), 'sugestao_motor': det['sugestao'],
        }
        return self._gzcm_lancar_completar(resultado, linha, rateio, det, plano, params)

    def _gzcm_lancar_completar(self, resultado, linha, rateio, det, plano, params):
        if rateio:
            resultado['simulacao'] = self._gzcm_api().simular(linha.id, self._gzcm_decisao_lancar(
                linha, rateio, params.get('partner_id'), params.get('descricao')))
            return resultado
        alvo = det['sugestao'].get('alvo') or {}
        conta = (alvo.get('rateio') or [{}])[0].get('account_id') if det['sugestao']['acao'] \
            == 'lancar' else (det['categorias_habituais'] or [{}])[0].get('id')
        if conta:
            registro = self.env['account.account'].browse(conta)
            resultado['conta_sugerida'] = {'account_id': conta, 'ocorrencias': None,
                                           'conta': '%s %s' % (registro.code, registro.name)}
            resultado['aviso'] = self.env._("Suggested account: %s. Confirm before applying.",
                                            resultado['conta_sugerida']['conta'])
        resultado['falta_informar'] = self.env._(
            "Inform 'conta' (code) or 'linhas' for a split, and call again to get the token.")
        resultado.pop('token', None)
        resultado.pop('expira_em', None)
        plano.gz_marcar_falha(self.env._("plan without account"))
        return resultado

    def _gzcm_lancar_aplicar(self, token):
        plano = self._gzcm_plano().gz_resgatar(token, operacao='extrato_lancar')
        linha, valores = self._gzcm_linha_do_plano(plano), plano.gz_valores
        rateio = valores.get('rateio') or []
        if not rateio:
            raise UserError(self.env._("The plan has no account. Inform 'conta' and plan again."))
        self._gz_verificar_alcada(abs(linha.amount), self.env._(
            "Posting from the bank statement: %s", linha.payment_ref or linha.id),
            documento=linha.move_id or linha)
        res = self._gzcm_aplicar(linha.id, self._gzcm_decisao_lancar(
            linha, rateio, valores.get('partner_id'), valores.get('descricao')), token)
        linha.invalidate_recordset(['is_reconciled'])
        resultado = {
            'aplicado': True, 'statement_line_id': linha.id, 'move_id': linha.move_id.id,
            'lancamento': linha.move_id.name, 'contas': [r['conta'] for r in rateio],
            'valor': round(abs(linha.amount), 2), 'conciliado': linha.is_reconciled,
            **self._gz_bloco_empresas(),
            'proximas_pendentes': self._gz_proximas_pendentes(linha),
            'aviso': res['mensagem'], 'decisao_id': res['decisao_id'],
            'proxima_linha_id': res['proxima_linha_id'],
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado

    def _gz_extrato_lancar_lote(self, params):
        """extrato_lancar_lote → ``gzc.api.classificar_lote`` (token = ``chave``)."""
        if not params.get('token'):
            return super()._gz_extrato_lancar_lote(params)  # plan phase: pure gateway code
        plano = self._gzcm_plano().gz_resgatar(params['token'], operacao='extrato_lote')
        valores = plano.gz_valores
        rateio = [{'account_id': valores['account_id'],
                   'partner_id': valores.get('partner_id') or None,
                   'rotulo': valores.get('descricao') or ''}]
        res = self._gzcm_api('update').classificar_lote(plano.gz_ids, rateio, params['token'])
        resultado = {
            'aplicado': True, 'classificadas': len(res['feitas']),
            'impedidas': [{'statement_line_id': p['id'], 'motivo': p['motivo']}
                          for p in res['puladas']],
            'lote_id': res['lote_id'], **self._gz_bloco_empresas(),
        }
        if res['puladas']:
            resultado['aviso'] = self.env._(
                "%(ok)s posted, %(nao)s skipped (listed with the reason): the batch is NOT "
                "complete.", ok=len(res['feitas']), nao=len(res['puladas']))
        plano.gz_marcar_aplicado(resultado)
        return resultado

    def _gz_extrato_transferir(self, params):
        """extrato_transferir → ``gzc.api.simular`` (plan) / ``gzc.api.aplicar`` ``transferir``."""
        if params.get('token'):
            return self._gzcm_transferir_aplicar(params['token'])
        resultado = super()._gz_extrato_transferir(params)  # plan phase: pure gateway code
        plano = self._gzcm_plano().gz_resgatar(resultado['token'], operacao='extrato_transferir')
        decisao = self._gzcm_decisao_transferir(resultado['statement_line_id'], plano.gz_valores)
        simulacao = self._gzcm_api().simular(resultado['statement_line_id'], decisao)
        if simulacao.get('bloqueios'):
            plano.gz_marcar_falha('; '.join(map(str, simulacao['bloqueios'])))
            raise UserError('\n'.join(map(str, simulacao['bloqueios'])))
        resultado['simulacao'] = simulacao
        return resultado

    def _gzcm_decisao_transferir(self, linha_id, valores):
        """``decisao`` ``transferir``; reuses the other side the engine found for this journal."""
        decisao = {'acao': 'transferir', 'journal_destino_id': int(valores['journal_destino_id']),
                   'justificativa': valores.get('descricao') or ''}
        sug = self._gzcm_api().detalhe(linha_id)['sugestao']
        alvo = sug.get('alvo') or {}
        if sug['acao'] == 'transferir' and alvo.get('journal_destino_id') in (
                False, None, decisao['journal_destino_id']):
            if alvo.get('linha_par_id'):
                decisao['linha_par_id'] = alvo['linha_par_id']
            elif alvo.get('aml_ids'):
                decisao['aml_ids'] = alvo['aml_ids']
            decisao['sugestao_impressao'] = sug['impressao']
        return decisao

    def _gzcm_casada_com(self, decisao):
        """Name of the entry of the other side (old answer), or ``False``."""
        if decisao.get('linha_par_id'):
            return self.env[LINHA].browse(decisao['linha_par_id']).move_id.name or False
        if decisao.get('aml_ids'):
            return ', '.join(self.env['account.move.line'].browse(
                decisao['aml_ids']).move_id.mapped('name')) or False
        return False

    def _gzcm_transferir_aplicar(self, token):
        plano = self._gzcm_plano().gz_resgatar(token, operacao='extrato_transferir')
        linha = self._gzcm_linha_do_plano(plano)
        decisao = self._gzcm_decisao_transferir(linha.id, plano.gz_valores)
        res = self._gzcm_aplicar(linha.id, decisao, token)
        destino = self.env['account.journal'].browse(decisao['journal_destino_id'])
        resultado = {
            'aplicado': True, 'statement_line_id': linha.id, 'origem': linha.journal_id.name,
            'destino': destino.name, 'valor': round(abs(linha.amount), 2),
            'metodo': 'transferencia',
            'casada_com': self._gzcm_casada_com(decisao),
            **self._gz_bloco_empresas(),
            'proximas_pendentes': self._gz_proximas_pendentes(linha),
            'aviso': res['mensagem'], 'decisao_id': res['decisao_id'],
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado

    def _gz_extrato_adiar(self, params):
        """extrato_adiar → ``gzc.api.adiar`` (with a responsible: To-Do activity)."""
        linha = self._gz_linha_do_extrato(params)
        motivo = (params.get('motivo') or '').strip()
        if not motivo:
            raise UserError(self.env._("Inform the reason (motivo)."))
        prazo = fields.Date.to_date(params.get('prazo')) if params.get('prazo') else \
            fields.Date.add(fields.Date.context_today(self), days=7)
        res = self._gzcm_api('update').adiar(
            [linha.id], fields.Date.to_string(prazo), motivo,
            int(params.get('responsavel_id') or self.env.uid), self._gzcm_chave())
        return {
            'sucesso': linha.id in res['feitas'], 'statement_line_id': linha.id,
            'valor': round(float(linha.amount), 2), 'motivo': motivo, 'prazo': str(prazo),
            'conciliado': False, **self._gz_bloco_empresas(),
            'proximas_pendentes': self._gz_proximas_pendentes(linha),
            'aviso': self.env._(
                "NOTHING was reconciled: the line stays in 'For later' with reason and date."),
            'puladas': res['puladas'],
        }

    def _gz_extrato_virar_regra(self, params):
        """extrato_virar_regra → ``gzc.api.regra_previa`` (plan) / ``regra_salvar`` (token)."""
        if params.get('token'):
            return self._gzcm_regra_aplicar(params['token'])
        padrao = (params.get('padrao') or '').strip()
        if not padrao:
            if not params.get('statement_line_id'):
                raise UserError(self.env._("Inform 'padrao' or 'statement_line_id'."))
            padrao = self._gz_padrao_da_descricao(
                self._gz_linha_do_extrato(params).payment_ref or '')
        conta = self._gz_conta_do_rateio(
            {'conta': params.get('conta'), 'account_id': params.get('account_id')}, 1)
        vals = self._gzcm_vals_regra(padrao, conta, params)
        previa = self._gzcm_api().regra_previa(vals)
        if previa.get('erros'):
            raise UserError('\n'.join(map(str, previa['erros'])))
        plano = self._gzcm_plano().gz_criar(operacao='extrato_regra',
                                            modelo='account.reconcile.model', res_ids=[],
                                            valores={'vals': vals, 'padrao': padrao},
                                            resumo=self.env._("rule '%s'", vals['nome']))
        return {'plano': True, 'nome': vals['nome'], 'padrao': padrao,
                'conta': '%s %s' % (conta.code, conta.name),
                'ocorrencias_no_historico': previa['historico']['total'], 'token': plano.token,
                'expira_em': plano.expira_em, 'nada_foi_gravado': True, 'previa': previa,
                'aviso': self.env._("The rule will SUGGEST this account for future lines "
                                    "matching '%s'. Check the preview first.", padrao)}

    def _gzcm_vals_regra(self, padrao, conta, params):
        """``vals`` of ``gzc.api.regra_previa``: text contains ``padrao`` → 100% to ``conta``."""
        return {'nome': params.get('nome') or 'Auto: %s' % padrao,
                'condicoes': {'texto': padrao, 'journal_ids': [int(params['journal_id'])]
                              if params.get('journal_id') else []},
                'acao': {'linhas': [{'account_id': conta.id, 'amount_type': 'percentage',
                                     'amount_string': '100'}]},
                'destino': 'sugerir', 'trigger': 'manual', 'company_ids': [self.env.company.id]}

    def _gzcm_regra_aplicar(self, token):
        plano = self._gzcm_plano().gz_resgatar(token, operacao='extrato_regra')
        vals = plano.gz_valores['vals']
        api = self._gzcm_api('create')
        previa = api.regra_previa(vals)  # revalidated: the base may have changed since the plan
        if previa.get('erros') or not previa.get('token'):
            raise UserError('\n'.join(map(str, previa.get('erros') or ['preview refused'])))
        res = api.regra_salvar(vals, False, token, previa['token'])
        resultado = {
            'aplicado': True, 'reconcile_model_id': (res['regra_ids'] or [False])[0],
            'nome': vals['nome'], 'padrao': plano.gz_valores['padrao'],
            'regra_ids': res['regra_ids'], 'aplicadas': res['aplicadas'],
            **self._gz_bloco_empresas(),
            'aviso': self.env._("Rule created (outcome: suggest). Follow it for a few weeks."),
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado
