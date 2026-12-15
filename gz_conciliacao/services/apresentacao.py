# -*- coding: utf-8 -*-
"""Display helpers of the ``gzc.api`` (decisao_admin §2.4, §3.4, §4.1) — owner: T10.

Turns a stored ``gzc.sugestao`` (engine output in integer cents, evidence
*codes*) into the JSON the OWL screen consumes (``static/tests/fixtures.js``):

* chips / evidences / reasons are rebuilt **from the evidence codes** with
  ``env._()`` (English source, pt_BR through the .po) — the engine's own
  English sentences are kept only as ``detalhe`` (tooltip);
* summary (``resumo``) and main action label (``acao_principal.rotulo``,
  e.g. "Pay bill from Truxton", "Post to Bank fees", "Reconcile both sides");
* target (``alvo``) with money in currency units and the open items as
  candidate dicts (same shape as ``buscar_candidatos``).

Read-only: no write and no ``sudo`` to read candidates. The only ``sudo``
is to read the *name* of another group company (an intercompany target),
exactly as the applier does for its messages.
"""
import re

from odoo import fields

from . import candidatos as svc_candidatos

#: Display order of the strengths (positives first, then the "but").
_PESO = {'forte': 0, 'media': 1, 'fraca': 2}

#: Words left out of the company short name.
_PALAVRAS_IGNORADAS = frozenset({
    'LTDA', 'ME', 'EPP', 'EIRELI', 'SA', 'S/A', 'S.A.', 'DE', 'DA', 'DO', 'DAS', 'DOS', 'E',
    'CIA', 'COMPANHIA', 'EMPRESA', 'SOCIEDADE', 'SIMPLES', 'MEI', 'SLU', 'INC', 'LLC', 'LTD',
})


def iso(valor):
    """Date/datetime → ISO string, falsy → ``False`` (JSON)."""
    if not valor:
        return False
    if hasattr(valor, 'hour'):
        return fields.Datetime.to_string(valor)
    return fields.Date.to_string(valor)


def reais(centavos):
    return round((centavos or 0) / 100.0, 2)


# --------------------------------------------------------------- companies
def sigla(company):
    """Short company name for the queue badge (FOR, MFU...).

    ``res.company.gzc_sigla`` (V16, editable in Settings) wins; empty → the
    initials of up to 3 significant words of the name (or its first 3 letters
    for a one-word name).
    """
    proprio = (company.gzc_sigla or '').strip().upper()
    if proprio:
        return proprio[:6]
    nome = (company.name or '').upper()
    palavras = [p for p in re.split(r'[\s\-_/.,]+', nome)
                if p and p not in _PALAVRAS_IGNORADAS and p[0].isalnum()]
    if not palavras:
        return nome[:3]
    if len(palavras) == 1:
        return palavras[0][:3]
    return ''.join(p[0] for p in palavras[:3])


def empresa_dict(company):
    return {'id': company.id, 'sigla': sigla(company)}


def rotulo_conta(conta):
    if not conta:
        return ''
    return ('%s %s' % (conta.code or '', conta.name or '')).strip()


# --------------------------------------------------------------- evidences
def _rotulos(env):
    """Short translated label per (code, is_contra).

    One assignment per line: a tuple key right after a ``_()`` call would be read
    as another translatable call by the .pot extractor.
    """
    r = {}
    r['valor_exato', False] = env._("exact amount")
    r['valor_diferenca', False] = env._("amount with a difference")
    r['valor_diferenca', True] = env._("the amount does not close")
    r['cnpj_igual', False] = env._("tax ID matches")
    r['raiz_cnpj', False] = env._("same group tax ID")
    r['raiz_cnpj', True] = env._("other branch of the tax ID")
    r['parceiro_na_linha', False] = env._("partner on the line")
    r['parceiro_na_linha', True] = env._("different partner")
    r['parceiro_aprendido', False] = env._("partner learned")
    r['nome_no_texto', False] = env._("name in the text")
    r['numero_doc_no_texto', False] = env._("document number in the text")
    r['vencimento_proximo', False] = env._("close to the due date")
    r['vencimento_distante', True] = env._("far from the due date")
    r['unico', False] = env._("only option")
    r['unico', True] = env._("other items fit")
    r['disputado', True] = env._("disputed by another line")
    r['regra', False] = env._("rule")
    r['padrao', False] = env._("learned from earlier postings")
    r['par_transferencia', False] = env._("other end found")
    r['aguardando_par', False] = env._("waiting for the other end")
    r['ordem_vencimento', False] = env._("oldest items first")
    r['historico_valor', True] = env._("unusual amount")
    r['possivel_duplicata', True] = env._("possible duplicate")
    r['documento_faltando', False] = env._("bill probably missing")
    return r


def _texto_evidencia(env, ev, rotulos, regras=None):
    """Translated text of one evidence dict (``Evidencia.to_dict()``)."""
    codigo, forca = ev.get('codigo'), ev.get('forca')
    dado = ev.get('dado') or {}
    contra = forca == 'contra'
    if codigo == 'vencimento_proximo' and isinstance(dado.get('dias'), int):
        return env._("%(n)s day(s) from the due date", n=dado['dias'])
    if codigo == 'vencimento_distante' and isinstance(dado.get('dias'), int):
        return env._("%(n)s days from the due date", n=dado['dias'])
    if codigo in ('padrao', 'parceiro_aprendido') and isinstance(dado.get('n_pos'), int):
        return env._("learned: %(n)s time(s)", n=dado['n_pos'])
    if codigo == 'unico' and contra and isinstance(dado.get('opcoes'), int):
        return env._("%(n)s options fit", n=dado['opcoes'])
    if codigo == 'regra' and regras is not None and dado.get('regra_id') in regras:
        return env._("rule: %(nome)s", nome=regras[dado['regra_id']])
    texto = rotulos.get((codigo, contra)) or rotulos.get((codigo, not contra))
    return texto or codigo or ''


def _json_dado(dado):
    if not isinstance(dado, dict):
        return {}
    return {str(k): (list(v) if isinstance(v, tuple) else v) for k, v in dado.items()}


def evidencias_json(env, evidencias, regras=None):
    """``[{codigo, forca, texto, dado, detalhe}]`` — ``texto`` translated from the code."""
    rotulos = _rotulos(env)
    return [{
        'codigo': ev.get('codigo'),
        'forca': ev.get('forca'),
        'texto': _texto_evidencia(env, ev, rotulos, regras),
        'dado': _json_dado(ev.get('dado')),
        'detalhe': ev.get('texto') or '',
    } for ev in evidencias or ()]


def _ordenadas(evidencias):
    positivas = sorted(((i, e) for i, e in enumerate(evidencias) if e['forca'] in _PESO),
                       key=lambda p: (_PESO[p[1]['forca']], p[0]))
    contra = [e for e in evidencias if e['forca'] == 'contra']
    return [e for _i, e in positivas], contra


def chips(evidencias):
    """Queue chips: up to 3 positive evidences (strong first) + the first "but"."""
    positivas, contra = _ordenadas(evidencias)
    saida = [{'codigo': e['codigo'], 'texto': e['texto'], 'forca': e['forca']}
             for e in positivas if e['forca'] in ('forte', 'media')][:3]
    if contra:
        saida.append({'codigo': contra[0]['codigo'], 'texto': contra[0]['texto'],
                      'forca': 'contra'})
    if not saida and positivas:
        e = positivas[0]
        saida.append({'codigo': e['codigo'], 'texto': e['texto'], 'forca': e['forca']})
    return saida


def motivos(env, evidencias):
    """Up to 3 strong/medium reasons + 1 "But: …" (§3.4), already translated."""
    positivas, contra = _ordenadas(evidencias)
    saida = [e['texto'] for e in positivas if e['forca'] in ('forte', 'media')][:3]
    if contra:
        saida.append(env._("But: %(motivo)s", motivo=contra[0]['texto']))
    return saida


_RE_TETO = re.compile(r'^Above the Ready limit of (.+)$')
_RE_ADIADA = re.compile(r'^Postponed until (.+)$')
#: Reservation notes of ``motor.camadas`` (§3.5): "The item 30 is reserved for the
#: transaction of 25/09", "The other end is reserved for another transaction".
_RE_RESERVA_ITEM = re.compile(r'^The item (\S+) is reserved for the transaction of (.+)$')
_RE_RESERVA_PONTA = re.compile(r'^The other end is reserved for the transaction of (.+)$')
_RE_RESERVA_OUTRA = re.compile(r'^The (item \S+|other end) is reserved for another transaction$')


def bloqueios(env, textos):
    """Translate the engine's fixed block texts; unknown ones pass through."""
    fixos = {
        "Involves another company": env._("Involves another company"),
        "Partner not identified": env._("Partner not identified"),
        "Circuit breaker on: green precision below the target":
            env._("Ready is paused for this company: recent green suggestions were corrected too "
              "often. A Manager can review them in 'To review'."),
        "Already reconciled": env._("Already reconciled"),
        "Foreign currency: manual posting only":
            env._("Foreign currency: post it from Accounting"),
        "Locked period: ask a Manager to move the lock date":
            env._("Locked period: ask a Manager to move the lock date"),
        "Too many combinations: use Match to pick the items":
            env._("Too many combinations: use Match to pick the items"),
        "large batch: too many open items in the window, use filters":
            env._("Too many open items in the period: narrow the filters"),
    }
    saida = []
    for texto in textos or ():
        if texto in fixos:
            saida.append(fixos[texto])
            continue
        m = _RE_TETO.match(texto)
        if m:
            saida.append(env._("Above the Ready limit of %(teto)s", teto=m.group(1)))
            continue
        m = _RE_ADIADA.match(texto)
        if m:
            saida.append(env._("Postponed until %(data)s", data=m.group(1)))
            continue
        m = _RE_RESERVA_ITEM.match(texto)
        if m:
            saida.append(env._("Open item %(item)s is reserved for the line of %(data)s",
                               item=m.group(1), data=m.group(2)))
            continue
        m = _RE_RESERVA_PONTA.match(texto)
        if m:
            saida.append(env._("The other end is reserved for the line of %(data)s",
                               data=m.group(1)))
            continue
        m = _RE_RESERVA_OUTRA.match(texto)
        if m:
            saida.append(env._("The other end is reserved for another line")
                         if m.group(1) == 'other end' else
                         env._("Open item %(item)s is reserved for another line",
                               item=m.group(1).split()[1]))
            continue
        saida.append(texto)
    return saida


# --------------------------------------------------------------- presenter
class Apresentador:
    """Builds the display JSON of a batch of suggestions with batched reads.

    ``sugestoes``: ``gzc.sugestao`` recordset (any number of lines).
    Every referenced item, account, partner, journal and rule is read once.
    """

    def __init__(self, env, sugestoes):
        self.env = env
        alvos = [(s.dados or {}).get('alvo') or {} for s in sugestoes]
        alternativas = [a.get('alvo') or {} for s in sugestoes
                        for a in ((s.dados or {}).get('alternativas') or [])]
        todos = alvos + alternativas
        aml_ids = {i for a in todos for i in (a.get('aml_ids') or [])}
        conta_ids = {r.get('account_id') for a in todos for r in (a.get('rateio') or [])
                     if r.get('account_id')}
        parceiro_ids = {a.get('partner_id') for a in todos if a.get('partner_id')}
        journal_ids = {a.get('journal_destino_id') for a in todos if a.get('journal_destino_id')}
        company_ids = {a.get('company_destino_id') for a in todos if a.get('company_destino_id')}
        AML = env['account.move.line']
        self.amls = AML.browse(sorted(aml_ids)).exists()
        if self.amls:
            self.amls.fetch(['date', 'date_maturity', 'move_name', 'ref', 'partner_id',
                             'account_id', 'balance', 'amount_residual', 'payment_id'])
            self.amls.partner_id.fetch(['name'])
            self.amls.account_id.fetch(['code', 'name', 'account_type'])
        self.por_aml = {a.id: a for a in self.amls}
        self.contas = {c.id: c for c in env['account.account'].browse(sorted(conta_ids)).exists()}
        self.parceiros = {p.id: p for p in env['res.partner'].browse(sorted(parceiro_ids)).exists()}
        self.journals = {j.id: j for j in env['account.journal'].browse(sorted(journal_ids)).exists()}
        # sudo: only the name of another group company (never its data).
        self.empresas = {c.id: c for c in env['res.company'].sudo().browse(sorted(company_ids))
                         .exists()}
        regras = sugestoes.regra_id
        self.regras = {r.id: r.name for r in regras}

    # ------------------------------------------------------------ items
    def item(self, aml, reservado_por=None):
        """One open item in the ``buscar_candidatos`` shape."""
        return {
            'aml_id': aml.id,
            'data': iso(aml.date),
            'vencimento': iso(aml.date_maturity),
            'documento': aml.ref or aml.move_name or '',
            'parceiro': aml.partner_id.name or '',
            'conta': rotulo_conta(aml.account_id),
            'original': abs(aml.balance),
            'em_aberto': abs(aml.amount_residual),
            'tipo': svc_candidatos.tipo_candidato(aml, aml.account_id.account_type),
            'reservado_por': reservado_por,
        }

    # ------------------------------------------------------------- target
    def alvo(self, alvo, acao, valor_linha):
        """Engine ``Alvo`` dict (cents) → screen ``alvo`` (currency units + items)."""
        if not alvo:
            return None
        itens = [self.item(self.por_aml[i]) for i in alvo.get('aml_ids') or []
                 if i in self.por_aml]
        rateio = [{
            'account_id': r.get('account_id') or False,
            'valor': abs(reais(r.get('valor'))),
            'partner_id': r.get('partner_id') or False,
            'product_id': r.get('product_id') or False,
            'analytic_distribution': dict(r.get('analytic') or {}),
            'rotulo': r.get('rotulo') or '',
        } for r in alvo.get('rateio') or []]
        return {
            'aml_ids': list(alvo.get('aml_ids') or []),
            'valores': {str(k): abs(reais(v)) for k, v in (alvo.get('valores') or {}).items()},
            'linhas_irmas': list(alvo.get('linhas_irmas') or []),
            'rateio': rateio,
            'partner_id': alvo.get('partner_id') or False,
            'journal_destino_id': alvo.get('journal_destino_id') or False,
            'company_destino_id': alvo.get('company_destino_id') or False,
            'linha_par_id': alvo.get('linha_par_id') or False,
            'descricao': self.descricao(acao, alvo, valor_linha),
            'itens': itens,
        }

    def _parceiro_alvo(self, alvo):
        parceiro = self.parceiros.get(alvo.get('partner_id'))
        if parceiro:
            return parceiro.name
        nomes = {self.por_aml[i].partner_id.name for i in alvo.get('aml_ids') or []
                 if i in self.por_aml and self.por_aml[i].partner_id}
        return nomes.pop() if len(nomes) == 1 else ''

    def _tipo_titulo(self, alvo, valor_linha):
        tipos = {self.por_aml[i].account_id.account_type for i in alvo.get('aml_ids') or []
                 if i in self.por_aml}
        if tipos == {'liability_payable'}:
            return self.env._("Payable")
        if tipos == {'asset_receivable'}:
            return self.env._("Receivable")
        return self.env._("Payment") if valor_linha < 0 else self.env._("Receipt")

    def descricao(self, acao, alvo, valor_linha):
        """Short description of the target ("Payable · Truxton · NF 1236")."""
        if not alvo:
            return ''
        if acao == 'casar':
            ids = [i for i in alvo.get('aml_ids') or [] if i in self.por_aml]
            partes = [self._tipo_titulo(alvo, valor_linha)]
            parceiro = self._parceiro_alvo(alvo)
            if parceiro:
                partes.append(parceiro)
            if len(ids) == 1:
                aml = self.por_aml[ids[0]]
                doc = aml.ref or aml.move_name
                if doc:
                    partes.append(doc)
            elif ids:
                partes.append(self.env._("%(n)s items", n=len(ids)))
            return ' · '.join(partes)
        if acao == 'lancar':
            contas = [self.contas.get(r.get('account_id')) for r in alvo.get('rateio') or []]
            contas = [c for c in contas if c]
            if not contas:
                return ''
            if len(contas) == 1:
                return self.env._("Post to %(conta)s (%(codigo)s)", conta=contas[0].name,
                         codigo=contas[0].code)
            return self.env._("Post split across %(n)s accounts", n=len(contas))
        if acao == 'transferir':
            journal = self.journals.get(alvo.get('journal_destino_id'))
            if journal:
                return self.env._("Transfer to %(conta)s", conta=journal.name)
            return self.env._("Internal transfer")
        if acao == 'intercompany':
            empresa = self.empresas.get(alvo.get('company_destino_id'))
            journal = self.journals.get(alvo.get('journal_destino_id'))
            destino = journal.name if journal else (empresa.name if empresa else '')
            return self.env._("Transfer to %(destino)s", destino=destino) if destino else \
                self.env._("Transfer to a group company")
        return ''

    # ------------------------------------------------- summary and button
    def resumo(self, dados, evidencias):
        exibicao = dados.get('exibicao')
        acao = dados.get('acao')
        alvo = dados.get('alvo') or {}
        codigos = {e['codigo'] for e in evidencias}
        valor = dados.get('valor') or 0
        if exibicao == 'atencao':
            if 'possivel_duplicata' in codigos:
                return self.env._("Possible duplicate")
            if 'disputado' in codigos:
                return self.env._("Disputed with another line")
            n = len(dados.get('alternativas') or [])
            if n:
                return self.env._("%(n)s options: choose one", n=n)
        if acao in (None, 'nenhuma'):
            if 'documento_faltando' in codigos:
                return self.env._("No suggestion · bill probably missing")
            return self.env._("No suggestion")
        if acao == 'lancar':
            contas = [self.contas.get(r.get('account_id')) for r in alvo.get('rateio') or []]
            contas = [c for c in contas if c]
            nome = contas[0].name if len(contas) == 1 else self.env._("%(n)s accounts", n=len(contas))
            if dados.get('regra_id'):
                return self.env._("%(conta)s (rule)", conta=nome)
            if dados.get('padrao_id'):
                return self.env._("%(conta)s (learned)", conta=nome)
            return nome
        if acao == 'casar':
            return self.descricao('casar', alvo, valor)
        if acao in ('transferir', 'intercompany'):
            # Without a target yet (other end not arrived) the summary still names the action.
            base = self.descricao(acao, alvo, valor) or (
                self.env._("Internal transfer") if acao == 'transferir'
                else self.env._("Transfer to a group company"))
            if alvo.get('linha_par_id'):
                return self.env._("%(base)s · other end found", base=base)
            if 'aguardando_par' in codigos:
                return self.env._("%(base)s · waiting for the other end", base=base)
            return base
        return ''

    def acao_principal(self, dados):
        """``{rotulo, acao}`` of the main button; ``acao`` is the panel tab."""
        exibicao = dados.get('exibicao')
        acao = dados.get('acao')
        alvo = dados.get('alvo') or {}
        valor = dados.get('valor') or 0
        if acao in (None, 'nenhuma') or exibicao == 'sem':
            return {'rotulo': self.env._("Post"), 'acao': 'lancar'}
        aba = 'transferir' if acao in ('transferir', 'intercompany') else acao
        if exibicao == 'atencao':
            if aba == 'casar':
                return {'rotulo': self.env._("Pay the selected bill") if valor < 0
                        else self.env._("Receive the selected invoice"), 'acao': aba}
            return {'rotulo': self.env._("Choose an option"), 'acao': aba}
        if aba == 'casar':
            parceiro = self._parceiro_alvo(alvo)
            n = len(alvo.get('aml_ids') or [])
            tipos = {self.por_aml[i].account_id.account_type for i in alvo.get('aml_ids') or []
                     if i in self.por_aml}
            if parceiro and tipos <= {'liability_payable', 'asset_receivable'} and tipos:
                if valor < 0:
                    rotulo = self.env._("Pay bill from %(parceiro)s", parceiro=parceiro) if n == 1 \
                        else self.env._("Pay %(n)s bills from %(parceiro)s", n=n, parceiro=parceiro)
                else:
                    rotulo = self.env._("Receive invoice from %(parceiro)s", parceiro=parceiro) if n == 1 \
                        else self.env._("Receive %(n)s invoices from %(parceiro)s", n=n, parceiro=parceiro)
            else:
                rotulo = self.env._("Match %(n)s item(s)", n=n)
            return {'rotulo': rotulo, 'acao': aba}
        if aba == 'lancar':
            contas = [self.contas.get(r.get('account_id')) for r in alvo.get('rateio') or []]
            contas = [c for c in contas if c]
            if len(contas) == 1:
                return {'rotulo': self.env._("Post to %(conta)s", conta=contas[0].name), 'acao': aba}
            return {'rotulo': self.env._("Post %(n)s split lines", n=len(contas)), 'acao': aba}
        if alvo.get('linha_par_id') or alvo.get('aml_ids'):
            return {'rotulo': self.env._("Reconcile both sides"), 'acao': aba}
        return {'rotulo': self.env._("Register the transfer"), 'acao': aba}

    # ------------------------------------------------------------ queue row
    def linha_fila(self, dados):
        """Display part of a queue row from the stored ``dados``."""
        evidencias = evidencias_json(self.env, dados.get('evidencias'), self.regras)
        return {
            'resumo': self.resumo(dados, evidencias),
            'chips': chips(evidencias),
            'acao_principal': self.acao_principal(dados),
            'bloqueios': bloqueios(self.env, dados.get('bloqueios')),
        }

    def sugestao(self, sug):
        """Panel ``sugestao`` block from one ``gzc.sugestao``."""
        dados = sug.dados or {}
        evidencias = evidencias_json(self.env, dados.get('evidencias'), self.regras)
        diferenca = dados.get('diferenca')
        return {
            'acao': sug.acao,
            'alvo': self.alvo(dados.get('alvo'), sug.acao, dados.get('valor') or 0),
            'diferenca': self.diferenca(diferenca),
            'faixa': sug.faixa_motor,
            'exibicao': sug.exibicao,
            'camada': sug.camada or 'nada',
            'motivos': motivos(self.env, evidencias),
            'evidencias': evidencias,
            'bloqueios': bloqueios(self.env, dados.get('bloqueios')),
            'impressao': sug.impressao or '',
        }

    def diferenca(self, diferenca):
        if not diferenca:
            return None
        return {
            'valor': reais(diferenca.get('valor')),
            'modo': diferenca.get('modo') or None,
            'natureza': diferenca.get('natureza') or None,
            'account_id': diferenca.get('account_id') or None,
            'material': bool(diferenca.get('material')),
        }

    def alternativas(self, sug, valor_linha):
        saida = []
        for alt in (sug.dados or {}).get('alternativas') or []:
            alvo = self.alvo(alt.get('alvo'), alt.get('acao'), valor_linha)
            rotulo = (alvo or {}).get('descricao') or ''
            itens = (alvo or {}).get('itens') or []
            if len(itens) == 1 and itens[0].get('vencimento'):
                rotulo = self.env._("%(descricao)s · due %(data)s", descricao=rotulo,
                                    data=fields.Date.from_string(
                                        itens[0]['vencimento']).strftime('%d/%m'))
            saida.append({
                'acao': alt.get('acao'),
                'exibicao': alt.get('exibicao'),
                'rotulo': rotulo,
                'valor': abs(reais(alt.get('valor'))),
                'alvo': alvo,
                'diferenca': self.diferenca(alt.get('diferenca')),
            })
        return saida


def decisao_da_sugestao(sug):
    """The ``decisao`` dict (§2.4 schema) that accepts ``sug`` as it is (batch confirm)."""
    dados = sug.dados or {}
    alvo = dados.get('alvo') or {}
    acao = sug.acao
    decisao = {'acao': acao, 'sugestao_impressao': sug.impressao or '', 'justificativa': ''}
    if alvo.get('partner_id'):
        decisao['partner_id'] = alvo['partner_id']
    if acao == 'casar':
        decisao['aml_ids'] = list(alvo.get('aml_ids') or [])
        decisao['valores'] = {str(k): abs(reais(v)) for k, v in (alvo.get('valores') or {}).items()}
        decisao['linhas_irmas'] = list(alvo.get('linhas_irmas') or [])
        dif = dados.get('diferenca') or {}
        decisao['diferenca'] = {'modo': dif.get('modo') or None,
                                'account_id': dif.get('account_id') or None} if dif.get('modo') \
            else {'modo': None, 'account_id': None}
    elif acao == 'lancar':
        decisao['rateio'] = [{
            'account_id': r.get('account_id'),
            'valor': abs(reais(r.get('valor'))),
            'partner_id': r.get('partner_id') or None,
            'product_id': r.get('product_id') or None,
            'analytic_distribution': dict(r.get('analytic') or {}),
            'rotulo': r.get('rotulo') or '',
        } for r in alvo.get('rateio') or []]
    elif acao in ('transferir', 'intercompany'):
        for chave in ('journal_destino_id', 'company_destino_id', 'linha_par_id'):
            if alvo.get(chave):
                decisao[chave] = alvo[chave]
        if alvo.get('aml_ids'):
            decisao['aml_ids'] = list(alvo['aml_ids'])
    return decisao
