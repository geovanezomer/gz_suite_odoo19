# -*- coding: utf-8 -*-
"""**Alteração do contrato no núcleo** (onda 3 do ciclo do contrato, T1-A, 25/11/2026).

A regra do "Editar contrato" sobe da tela (`gz_portal_recepcao/models/editar.py`) para o vínculo
do TITULAR, para o balcão, o site e o backend chamarem a MESMA conta (porte do desenho do 20,
`alteracao_contrato.py`, com os TEXTOS do 19). Neste tempo (T1) NADA chama este caminho ainda: o
balcão continua com o dele, e o adaptador do balcão (implementador C) prova, formulário por
formulário, que os dois dão o mesmo resultado (a "fotografia"). Por isso:

* `_gz_previa_alteracao(mudancas)` — nada é gravado. Devolve o "o que vai acontecer" (erro,
  resumo antes → depois com valores CRUS, termos, mensalidade, limite do plano, versão) e o `plano`
  que quem gera os termos executa, mais os ATOS (`alteracao_regra.classificar`), o que não assina
  (`sem_termo`), `precisa_assinar` e o "quanto custa" (`custo`);
* `_gz_aplicar_alteracao(mudancas, versao)` — confere o papel, trava as linhas da família, refaz a
  prévia e confere a versão. T3 (D2, O3T3A): grava NA HORA o que não assina (`plano["dados_livres"]`,
  `_gz_aplicar_dados_livres`: o cadastro com a marca `gz_dado_livre`, o evento "correcao" com o
  antes → depois e a nota no titular) e devolve a prévia, com o `plano`, para o balcão montar o
  pedido e os termos do RESTO como hoje (só dado livre: nenhum pedido, nenhum termo);
* `_gz_conferir_correcao_dependente` e `_gz_conferir_cpf_novo` — chamáveis um a um pelo adaptador
  do balcão, para manter a ORDEM dos erros do formulário;
* `_gz_bloqueio_exclusao()` — por que o dependente não sai pela recepção (multa ou permanência dele):
  a regra é do núcleo; no T1 o balcão continua com a cópia dele (no T2 passa a delegar);
* `_gz_termos_dos_atos(atos)` — o gancho que a ponte `gz_contratos_clinica` sobrescreve (ato →
  termo); no núcleo, `[]` (sem o módulo de contratos não há termo a assinar).

`mudancas` (todas as chaves opcionais; o formato do 20 sem `trocar` e sem `data_saida`)::

    {"titular": {"name", "data_nascimento" (ISO), "sexo", "zip", "street", "street2", "city",
                 "state_id"},               # o e-mail é IGNORADO (só pelo "Atualizar contato")
     "uc": "número novo da UC",             # a família inteira (aditivo, bloco `uc`)
     "dependentes": {vínculo_id: {"name", "data_nascimento", "vat", "gz_nome_mae", "gz_nome_pai",
                                  "phone", "email"}},   # o contato do dependente: dado livre (D2)
     "excluir": {vínculo_id: "motivo"},
     "incluir": [pessoa],                   # JÁ validadas por quem chama (o balcão, pelo site)
     "cancelar": {"motivo": "..."}}         # sozinho: a prévia do cancelamento

O núcleo não importa o `gz_clinica_adesao` (validação do site, `primeiro_nome_seguro`): os nomes
nas frases de recusa podem vir de quem chama (argumento `nome`).
"""
import hashlib
import json

from markupsafe import Markup

from odoo import _, api, models
from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade
from odoo.exceptions import UserError, ValidationError

from . import alteracao_regra
from .aditivo import CAMPOS_DEPENDENTE_ADITIVO, CAMPOS_TITULAR_ADITIVO, _valor_json
from .alteracao_regra import CAMPOS_CONTATO_DEPENDENTE, CAMPOS_IDENTIDADE, \
    CAMPOS_LIVRES_TITULAR, classificar, normal
from .contato import email_valido
from .familia_frases import TEXTO_EXCLUSAO_GESTOR, TEXTO_MUDOU_CONTRATO, \
    frase_troca_sem_vaga  # noqa: F401
from .gz_marcas import MARCA
from .uc import so_digitos

#: os rótulos do cadastro (os mesmos do "Editar contrato", `editar.py:96-99`)
ROTULOS = {"name": "Nome", "data_nascimento": "Nascimento", "sexo": "Sexo", "email": "E-mail",
           "zip": "CEP", "street": "Endereço", "street2": "Complemento e bairro",
           "city": "Cidade", "state_id": "UF", "vat": "CPF", "gz_nome_mae": "Nome da mãe",
           "gz_nome_pai": "Nome do pai", "uc": "UC (conta de luz)", "phone": "Celular"}
#: D2 (O3T3A): o que cada um muda SEM termo — o titular, endereço, sexo e a grafia do nome; o
#: dependente, a grafia do nome e o contato. O resto do cadastro só pelo aditivo.
CAMPOS_LIVRES_GRAVAR = {"titular": CAMPOS_LIVRES_TITULAR + ("name",),
                        "dependente": ("name",) + CAMPOS_CONTATO_DEPENDENTE}
#: de onde veio a alteração (o registro do evento "correcao")
ORIGENS = {"balcao": "Gestão de Contratos (Editar contrato)", "site": "autoatendimento",
           "backend": "Odoo"}
ROTULO_SAI = "Sai do contrato"
ROTULO_ENTRA = "Entra no contrato"
#: os textos de recusa do 19 (`editar.py:69-92` e :377, :387, :425, :430, :564)
TEXTO_OUTRA_PESSOA = ("Mudou o %(c)s de %(n)s: parece OUTRA pessoa. Para trocar, use \"Pôr "
                      "outra pessoa no lugar\" (sai %(n)s, entra a nova). Se é a mesma pessoa com o cadastro "
                      "errado, fale com o gestor.")
#: Q60 (o texto ÚNICO da saída barrada) e a versão que mudou: moram nas frases da família
#: (`familia_frases.py`, obra ARQ F3); os nomes continuam aqui para quem já os importava.
TEXTO_DEPENDENTE_FORA = ("O contrato mudou nesta página (um dependente saiu ou não é desta "
                         "família). Recarregue e tente de novo.")
TEXTO_NADA_MUDOU = "Nada mudou: inclua um dependente ou corrija um dado para continuar."
#: o rótulo de cada campo de identidade na frase "Mudou o CPF e nome de …" (`editar.py:415-418`)
ROTULOS_IDENTIDADE = (("vat", "CPF"), ("name", "nome"), ("data_nascimento", "nascimento"))


def _moeda(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _primeiro(nome):
    """A primeira palavra do nome, com a inicial maiúscula (sem a máscara do balcão)."""
    partes = (nome or "").split()
    return partes[0].capitalize() if partes else ""


def _curtos(nomes):
    """Os primeiros nomes; quando dois são iguais, o nome inteiro dos dois."""
    primeiros = [_primeiro(n) for n in nomes]
    return [(" ".join((n or "").split()) if primeiros.count(p) > 1 else p)
            for n, p in zip(nomes, primeiros)]


def _cpf_formatado(digitos):
    return "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:]) \
        if len(digitos) == 11 else False


def _cru(campo, valor):
    """O valor do resumo, sem formatar (a tela formata): data ISO, CPF em dígitos, UF pelo id."""
    if campo == "state_id":
        return normal("state_id", valor)
    if campo == "vat":
        return so_digitos(valor if isinstance(valor, str) else "")
    if campo == "data_nascimento":
        return str(valor or "")[:10]
    return valor or ""


class VinculoAlteracao(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    # ══ a exclusão pela recepção (ENG-6) ══════════════════════════════════════════════════════
    @api.private
    def _gz_bloqueio_exclusao(self):
        """Por que ESTE dependente não sai pela recepção ("" = pode sair): a multa do vínculo dele
        (`gz_calcular_multa`) ou a permanência mínima dele ainda correndo (`gz_permanencia_ate`).
        O dependente comum não tem nenhuma das duas (a multa e a permanência são da família, no
        titular); quem tem é, por exemplo, o ex-titular que ficou como dependente numa
        transferência de titularidade (leva o início do contrato dele). O dia é o da unidade."""
        self.ensure_one()
        vinculo = self.sudo()
        unidade = vinculo.convenio_id.convenio_company_id
        hoje = unidade._gz_hoje() if unidade else hoje_da_unidade(vinculo.env)   # ARQ-1
        valor, _meses = vinculo.gz_calcular_multa(hoje)
        if valor:
            return _("há multa de saída antecipada no contrato dele")
        if vinculo.gz_permanencia_ate and vinculo.gz_permanencia_ate > hoje:
            return _("a permanência mínima dele vai até %s") % vinculo.gz_permanencia_ate.strftime(
                "%d/%m/%Y")
        return ""

    @api.private
    def _gz_recusa_saida(self):
        """Q60 (correção 1 da obra 0512): a RECUSA da saída deste dependente, com o texto único
        (`TEXTO_EXCLUSAO_GESTOR`), ou "" quando pode sair. A regra é `_gz_bloqueio_exclusao`; todo
        canal (backend, balcão, portal, termo, saída pelo próprio, virar titular, mudar de titular)
        usa esta frase."""
        self.ensure_one()
        motivo = self._gz_bloqueio_exclusao()
        if not motivo:
            return ""
        return TEXTO_EXCLUSAO_GESTOR % {
            "n": _primeiro(self.sudo().paciente_id.name) or _("Este dependente"), "m": motivo}

    @api.private
    def _gz_exigir_saida_livre(self):
        """Q60: `UserError` com a recusa única quando a saída deste dependente está barrada."""
        recusa = self._gz_recusa_saida()
        if recusa:
            raise UserError(recusa)

    # ══ a versão (o contrato que a prévia viu) ════════════════════════════════════════════════
    @api.private
    def _gz_alteracao_versao(self):
        """A versão do contrato: o titular, a UC e a família (quem, dados, ativo, aguardando).
        Muda quando alguém altera o contrato entre a prévia e a aplicação. (O balcão continua com
        a versão do FORMULÁRIO dele, `editar._gz_versao`.)"""
        self.ensure_one()
        vinculo = self.sudo()
        familia = vinculo._gz_vinculos_familia(vinculo.paciente_id, vinculo.convenio_id,
                                               incluir_pendentes=True).sudo().sorted("id")

        def pessoa(p):
            return [p.id, p.name or "", str(p.data_nascimento or ""), so_digitos(p.vat),
                    p.gz_nome_mae or "", p.gz_nome_pai or "", p.email or "", p.sexo or "",
                    p.zip or "", p.street or "", p.street2 or "", p.city or "", p.state_id.id]
        bruto = json.dumps([vinculo.id, vinculo.ativo, vinculo._gz_alteracao_uc_atual(),
                            pessoa(vinculo.paciente_id),
                            [[v.id, v.ativo, v.aguardando_aprovacao] + pessoa(v.paciente_id)
                             for v in familia]], default=str)
        return hashlib.sha256(bruto.encode()).hexdigest()[:32]

    def _gz_alteracao_uc_atual(self):
        self.ensure_one()
        return self.sudo().uc_id.numero or self.sudo().numero_identificacao or ""

    @api.private
    def _gz_alteracao_antes(self, familia=None):
        """O `antes` do `classificar`: o cadastro do titular, a UC e os dependentes ativos."""
        self.ensure_one()
        vinculo = self.sudo()
        if familia is None:
            familia = vinculo._gz_vinculos_familia(vinculo.paciente_id, vinculo.convenio_id).sudo()
        titular = vinculo.paciente_id
        dependentes = {}
        for dep in familia:
            pessoa = dep.paciente_id
            dados = {campo: _cru(campo, pessoa[campo]) for campo in CAMPOS_DEPENDENTE_ADITIVO}
            dados["cpf_completo"] = len(so_digitos(pessoa.vat)) == 11
            dependentes[str(dep.id)] = dados
        return {"titular": dict({campo: _cru(campo, titular[campo])
                                 for campo in CAMPOS_TITULAR_ADITIVO},
                                vat=so_digitos(titular.vat)),
                "uc": vinculo._gz_alteracao_uc_atual(),
                "cooperativa": bool(vinculo.convenio_is_cooperativa),
                "ativo": bool(vinculo.ativo), "dependentes": dependentes}

    # ══ as conferências, uma a uma (o adaptador do balcão chama na ordem do formulário) ═══════
    @api.private
    def _gz_conferir_correcao_dependente(self, dep, mudou, historico=None, nome=None):
        """Troca × correção (FR15): dois campos de identidade do dependente mudando juntos — o
        nome, o nascimento, o CPF que JÁ estava completo —, somados aos do `historico` (os campos
        de identidade mudados nos últimos 12 meses; sem ele — `None` —, o histórico real da pessoa,
        `_gz_identidade_historico`, O3T3B/C10), são OUTRA pessoa: recusa com "Trocar por outra
        pessoa". Um só é correção (aditivo).

        `mudou`: {campo do parceiro: valor novo} (o que não mudou é ignorado: recompara com o
        cadastro). `nome`: o nome na frase (o balcão passa o dele); sem ele, a primeira palavra do
        cadastro. Só esta regra: o CPF novo é `_gz_conferir_cpf_novo`, chamado depois."""
        pessoa = dep.sudo().paciente_id
        mudou = mudou if isinstance(mudou, dict) else {}
        completo = len(so_digitos(pessoa.vat)) == 11
        grafia_livre = alteracao_regra.D2_LIGADO
        trocados = set()
        for campo in CAMPOS_IDENTIDADE:
            if campo not in mudou or normal(campo, mudou[campo]) == normal(campo, pessoa[campo]):
                continue
            if campo == "vat" and not completo:
                continue
            if campo == "name" and grafia_livre and alteracao_regra.e_grafia(
                    pessoa.name, mudou[campo]):
                continue
            trocados.add(campo)
        if historico is None:
            historico = self._gz_identidade_historico(pessoa).get(pessoa.id, set()) \
                if trocados else set()
        trocados |= set(historico or ()) & set(CAMPOS_IDENTIDADE)
        if len(trocados) >= 2:
            rotulos = [rotulo for campo, rotulo in ROTULOS_IDENTIDADE if campo in trocados]
            raise UserError(TEXTO_OUTRA_PESSOA % {
                "n": nome or _primeiro(pessoa.name) or _("o dependente"),
                "c": " e ".join(rotulos)})
        return True

    @api.private
    def _gz_conferir_cpf_novo(self, digitos, pessoa=None, nome=None):
        """O CPF do dependente (`digitos`) não pode ser o do titular nem o de outro cadastro (o
        arquivado também conta). `pessoa`: o cadastro do próprio dependente (fica fora da busca).
        `nome`: o nome na frase (o balcão passa o nome NOVO validado; sem ele, o do cadastro).
        Como no 19, confere sempre que há CPF — mudado ou não (`editar.py:423-431`)."""
        self.ensure_one()
        digitos = so_digitos(digitos if isinstance(digitos, str) else "")
        if not digitos:
            return True
        quem = nome or (pessoa.sudo().name if pessoa else "") or ""
        if len(digitos) != 11:
            raise UserError(_("Confira o CPF de %s (11 números).") % quem)
        if digitos == so_digitos(self.sudo().paciente_id.vat):
            raise UserError(_("O CPF de %s é o mesmo do titular. Confira.") % quem)
        outro = self.env["res.partner"].sudo().with_context(active_test=False).search(
            [("vat", "in", [digitos, _cpf_formatado(digitos)]),
             ("id", "!=", pessoa.id if pessoa else 0)], limit=1)
        if outro:
            raise UserError(_("O CPF informado para %s já está em outro cadastro. Fale com "
                              "o gestor.") % quem)
        return True

    # ══ o gancho ato → termo (a ponte `gz_contratos_clinica` sobrescreve) ════════════════════
    @api.private
    def _gz_termos_dos_atos(self, atos):
        """Os termos que os `atos` geram. Sem o módulo de contratos, nenhum."""
        return []

    # ══ a prévia ══════════════════════════════════════════════════════════════════════════════
    @api.private
    def _gz_previa_alteracao(self, mudancas):
        """O que vai acontecer, sem gravar nada. Devolve::

            {"erro": "" ou a frase, "avisos": [...], "desfazer_saida": [...] (as frases do
             "Desfazer a saída", Q50 — chave própria, RA-10), "termos": [...] (`_gz_termos_dos_atos`),
             "resumo": [{"quem": "titular"|vid|"novo", "campo", "rotulo", "antes", "depois"}],
             "frases": [...], "mensalidade_antes", "mensalidade_depois" (texto),
             "mensalidade_muda": bool, "limite": {gz_previa_entrada}, "multa": float,
             "versao": str, "plano": {"aditivo", "excluir", "incluir" | "cancelar"},
             "atos": [...], "bloqueios": [...], "sem_termo": [...], "precisa_assinar": bool,
             "custo": {"mensalidade_antes", "mensalidade_depois", "taxa_inclusao", "multa"}}"""
        self.ensure_one()
        vazio = {"erro": "", "avisos": [], "desfazer_saida": [], "termos": [], "resumo": [],
                 "frases": [],
                 "mensalidade_antes": "", "mensalidade_depois": "", "mensalidade_muda": False,
                 "limite": {}, "multa": 0.0, "versao": "", "plano": {}, "atos": [],
                 "bloqueios": [], "sem_termo": [], "precisa_assinar": False, "custo": {}}
        try:
            return dict(vazio, **self.sudo()._gz_previa_ler(
                mudancas if isinstance(mudancas, dict) else {}))
        except (UserError, ValidationError) as erro:
            return dict(vazio, erro=str(erro.args[0] if erro.args else erro))

    def _gz_alteracao_valores(self, valores, permitidos):
        """`_gz_aditivo_valores` com a data inválida virando recusa (e não erro de programa)."""
        try:
            return self._gz_aditivo_valores(valores, permitidos)
        except (TypeError, ValueError):
            raise UserError(_("Confira a data de nascimento.")) from None

    def _gz_previa_ler(self, mudancas):
        self.ensure_one()
        vinculo = self
        if vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            raise UserError(_("A alteração parte do titular ativo do contrato."))
        titular = vinculo.paciente_id
        cancelar = mudancas.get("cancelar")
        if cancelar:
            if any(valor for chave, valor in mudancas.items() if chave != "cancelar"):
                raise UserError(_("O cancelamento encerra o contrato inteiro: faça-o sozinho, sem "
                                  "outras mudanças."))
            return vinculo._gz_previa_cancelar(cancelar)
        if mudancas.get("convenio"):
            raise UserError(_("Trocar de convênio é com o gestor: cancelamento deste contrato e "
                              "adesão nova no outro."))
        incluir = mudancas.get("incluir") or []
        if not isinstance(incluir, list) or not all(isinstance(p, dict) for p in incluir):
            raise UserError(_("Confira os dados de quem entra no contrato."))
        # BUG-06/C12 (o mesmo ponto do balcão, ANTES de tudo): titular com falecimento não ganha
        # dependente; exclusão e correção seguem livres
        if incluir:
            vinculo._gz_recusar_inclusao_se_titular_falecido(titular)
        familia = vinculo._gz_vinculos_familia(titular, vinculo.convenio_id).sudo().sorted("id")
        antes = vinculo._gz_alteracao_antes(familia)
        aditivo = {"titular": {}, "dependentes": {}}
        resumo, saida = [], []

        # ── o titular (o e-mail do formulário é ignorado: Q6, `editar.py:311-314`) ──
        pedido = mudancas.get("titular")
        pedido = {c: v for c, v in pedido.items() if c != "email"} \
            if isinstance(pedido, dict) else {}
        if "vat" in pedido:
            if normal("vat", pedido.pop("vat")) != normal("vat", titular.vat):
                raise UserError(_("O CPF do titular não muda pelo \"Editar contrato\": fale com o "
                                  "gestor."))
        novos_titular = vinculo._gz_alteracao_valores(pedido, CAMPOS_TITULAR_ADITIVO)
        for campo in alteracao_regra._ordenar(list(novos_titular)):
            valor = novos_titular[campo]
            atual = titular[campo]
            if normal(campo, atual) == normal(campo, valor):
                continue
            aditivo["titular"][campo] = valor.isoformat() if hasattr(valor, "isoformat") \
                else valor
            resumo.append({"quem": "titular", "campo": campo, "rotulo": ROTULOS[campo],
                           "antes": _cru(campo, atual), "depois": _cru(campo, valor)})

        # ── a UC: a família inteira (conferida pela regra do aditivo) ──
        texto_uc = mudancas.get("uc")
        if isinstance(texto_uc, str) and texto_uc.strip():
            para = " ".join(texto_uc.split())
            de = vinculo._gz_alteracao_uc_atual()
            if so_digitos(para) != so_digitos(de):
                vinculo._gz_aditivo_conferir_uc({"de": de, "para": para})
                aditivo["uc"] = {"de": de, "para": para}
                resumo.append({"quem": "titular", "campo": "uc", "rotulo": ROTULOS["uc"],
                               "antes": de, "depois": para})

        # ── os dependentes, na ordem do formulário (a família por id) ──
        excluir_pedido = mudancas.get("excluir") if isinstance(mudancas.get("excluir"), dict) \
            else {}
        deps_pedido = mudancas.get("dependentes") if isinstance(
            mudancas.get("dependentes"), dict) else {}
        por_id = {str(dep.id): dep for dep in familia}
        if any(str(chave) not in por_id for chave in list(excluir_pedido) + list(deps_pedido)):
            raise UserError(TEXTO_DEPENDENTE_FORA)
        excluir = {str(c): m for c, m in excluir_pedido.items()}
        dependentes = {str(c): v for c, v in deps_pedido.items()}
        corrigidos = {}
        for dep in familia:
            chave = str(dep.id)
            pessoa = dep.paciente_id
            if chave in excluir:
                motivo = " ".join(str(excluir[chave] or "").split())
                if not motivo:
                    raise UserError(_("Escolha por que %s sai do contrato.")
                                    % (_primeiro(pessoa.name) or _("o dependente")))
                dep._gz_exigir_saida_livre()
                excluir[chave] = motivo
                saida.append({"quem": dep.id, "campo": "sair", "rotulo": ROTULO_SAI,
                              "antes": "No contrato", "depois": motivo})
                continue
            if chave not in dependentes:
                continue
            pedido_dep = dependentes[chave] if isinstance(dependentes[chave], dict) else {}
            contato = {}
            if alteracao_regra.D2_LIGADO:
                # D2: o contato do dependente muda sem termo (com registro)
                contato = vinculo._gz_alteracao_contato_dependente(
                    pessoa, {c: v for c, v in pedido_dep.items()
                             if c in CAMPOS_CONTATO_DEPENDENTE})
                pedido_dep = {c: v for c, v in pedido_dep.items()
                              if c not in CAMPOS_CONTATO_DEPENDENTE}
            novos = vinculo._gz_alteracao_valores(pedido_dep, CAMPOS_DEPENDENTE_ADITIVO)
            mudou = {c: v for c, v in novos.items() if normal(c, pessoa[c]) != normal(c, v)}
            if not mudou and not contato:
                continue
            if not mudou:
                corrigidos[chave] = dict(contato)
                for campo, valor in contato.items():
                    resumo.append({"quem": dep.id, "campo": campo, "rotulo": ROTULOS[campo],
                                   "antes": pessoa[campo] or "", "depois": valor or ""})
                aditivo["dependentes"][chave] = dict(contato)
                continue
            nome_novo = mudou.get("name") or pessoa.name
            # T3 (C10, O3T3B): o histórico de identidade dos últimos 12 meses entra aqui (sem
            # `historico`, a conferência lê o da pessoa)
            vinculo._gz_conferir_correcao_dependente(dep, mudou)
            cpf_final = so_digitos(mudou["vat"] or "") if "vat" in mudou \
                else so_digitos(pessoa.vat)
            vinculo._gz_conferir_cpf_novo(cpf_final, pessoa, nome=nome_novo)
            corrigidos[chave] = dict(mudou, **contato)
            gravar = {}
            for campo in alteracao_regra._ordenar(list(mudou)):
                valor = mudou[campo]
                if campo == "vat":
                    valor = _cpf_formatado(so_digitos(valor or "")) or False
                gravar[campo] = valor.isoformat() if hasattr(valor, "isoformat") \
                    else (valor or False)
                resumo.append({"quem": dep.id, "campo": campo, "rotulo": ROTULOS[campo],
                               "antes": _cru(campo, pessoa[campo]),
                               "depois": _cru(campo, valor)})
            for campo, valor in contato.items():
                gravar[campo] = valor
                resumo.append({"quem": dep.id, "campo": campo, "rotulo": ROTULOS[campo],
                               "antes": pessoa[campo] or "", "depois": valor or ""})
            aditivo["dependentes"][chave] = gravar

        # ── quem entra (já validado por quem chama) ──
        entrada_resumo = [{"quem": "novo", "campo": "entrar", "rotulo": ROTULO_ENTRA,
                           "antes": "", "depois": " ".join(str(p.get("nome") or "").split())}
                          for p in incluir]
        if not resumo and not saida and not incluir:
            raise UserError(TEXTO_NADA_MUDOU)

        # ── os atos ──
        historico_pessoas = vinculo._gz_identidade_historico(
            [por_id[c].paciente_id.id for c in corrigidos]) if corrigidos else {}
        classificado = classificar(antes, {
            "titular": aditivo["titular"], "uc": (aditivo.get("uc") or {}).get("para"),
            "dependentes": corrigidos, "excluir": excluir, "incluir": incluir}, historico={
                c: historico_pessoas.get(por_id[c].paciente_id.id, set()) for c in corrigidos})
        if classificado["bloqueios"]:
            # as conferências acima já recusam com a frase do 19; isto é a rede de segurança
            raise UserError(_("Esta mudança não é feita pelo \"Editar contrato\": fale com o "
                              "gestor."))
        atos = classificado["atos"]

        # ── o limite do plano (dependentes, trocas, quarentena: a conta da aprovação) ──
        pessoas = vinculo._gz_pessoas_com_cadastro(incluir)
        # Q50 (correção 1 da obra 0512, REV-2): quem volta e saiu por engano tem o "Desfazer a
        # saída" do gestor — a frase do núcleo, ANTES da recusa (como no "Incluir de novo")
        dicas = vinculo._gz_frases_desfazer_saida(pessoas)
        limite = vinculo.gz_previa_entrada(saem=len(excluir), entram=len(incluir),
                                           pessoas=pessoas)
        if limite["erro"]:
            raise UserError("\n\n".join(dicas + [limite["erro"]]))

        # ── o plano (o que gera os termos) ──
        sem_termo_chaves = {(ato["quem"], campo) for ato in atos if not ato["assina"]
                            for campo in ato["campos"]}
        sem_termo = [linha for linha in resumo
                     if (linha["quem"], linha["campo"]) in sem_termo_chaves]
        plano = {}
        no_aditivo = [linha for linha in resumo if linha not in sem_termo]
        if no_aditivo:
            plano["aditivo"] = vinculo._gz_aditivo_do_plano(aditivo, no_aditivo, familia)
        if sem_termo:
            plano["dados_livres"] = sem_termo
        if excluir:
            plano["excluir"] = excluir
        if incluir:
            plano["incluir"] = incluir

        # ── quanto custa ──
        convenio = vinculo.convenio_id
        mensal_antes = vinculo.gz_mensalidade_da_familia(titular, convenio).get("total") or 0.0
        mensal_depois = mensal_antes + (convenio.valor_dependente or 0.0) * (
            len(incluir) - len(excluir))
        taxa = (vinculo.plano_id.taxa_inclusao_dependente or 0.0) * len(incluir)
        nomes_saem = _curtos([por_id[c].paciente_id.name for c in excluir])
        # BUG-3 (C2) e REAUD-2 (C3): a multa de quem sai — a regra única do motor
        # (`_gz_multa_da_saida`, a mesma do termo e do efeito); cada entrada isenta UMA saída, a de
        # maior multa (`_gz_pares_da_troca`)
        saem = self.browse([por_id[c].id for c in excluir])
        pares = self._gz_pares_da_troca(saem, len(incluir))
        multa_saida = self.env["gz.clinica.familia"]._gz_multa_da_saida(
            saem.sudo(), None, {"troca_ids": pares.ids})["valor"]
        nomes_entram = _curtos([str(p.get("nome") or "") for p in incluir])
        return {
            "avisos": dicas, "desfazer_saida": list(dicas),
            "termos": vinculo._gz_termos_dos_atos(atos),
            "resumo": resumo + saida + entrada_resumo,
            "frases": vinculo._gz_alteracao_frases(plano, limite, nomes_saem, nomes_entram,
                                                   mensal_antes, mensal_depois),
            "mensalidade_antes": _moeda(mensal_antes), "mensalidade_depois": _moeda(mensal_depois),
            "mensalidade_muda": round(mensal_antes, 2) != round(mensal_depois, 2),
            "limite": limite, "multa": multa_saida, "versao": vinculo._gz_alteracao_versao(),
            "plano": plano, "atos": atos, "bloqueios": [], "sem_termo": sem_termo,
            "precisa_assinar": alteracao_regra.precisa_assinar(atos),
            "custo": {"mensalidade_antes": mensal_antes, "mensalidade_depois": mensal_depois,
                      "taxa_inclusao": taxa, "multa": multa_saida}}

    def _gz_alteracao_contato_dependente(self, pessoa, pedido):
        """D2: {campo: valor novo} do contato do dependente (celular, e-mail) que MUDA de fato,
        conferido: o e-mail com a forma de e-mail, o celular com DDD (10 a 13 números); vazio tira.
        O contato de quem é titular (protegido) só muda pelo "Atualizar contato"."""
        mudou = {}
        nome = _primeiro(pessoa.name) or _("o dependente")
        for campo in CAMPOS_CONTATO_DEPENDENTE:
            if campo not in pedido:
                continue
            valor = " ".join(str(pedido[campo] or "").split())
            if campo == "email" and valor:
                valor = email_valido(valor)
                if not valor:
                    raise UserError(_("Confira o e-mail de %s.") % nome)
            if campo == "phone" and valor and not 10 <= len(so_digitos(valor)) <= 13:
                raise UserError(_("Confira o celular de %s (com o DDD).") % nome)
            if normal(campo, valor) != normal(campo, pessoa[campo]):
                mudou[campo] = valor or False
        if mudou and pessoa._gz_contato_protegido():
            raise UserError(_("%s é titular de um contrato: o contato dele só muda pelo "
                              "\"Atualizar contato\" (código no contato novo).") % nome)
        return mudou

    def _gz_aditivo_do_plano(self, aditivo, linhas, familia):
        """Os dados do aditivo no formato do `gz_aplicar_aditivo` (o mesmo `dados` do balcão), só
        com o que assina, e os rótulos ("nome", "Lia: nascimento", "UC")."""
        dados = {"titular": {}, "dependentes": {}}
        rotulos = []
        for linha in linhas:
            if linha["campo"] == "uc":
                dados["uc"] = aditivo["uc"]
                rotulos.append("UC")
            elif linha["quem"] == "titular":
                dados["titular"][linha["campo"]] = aditivo["titular"][linha["campo"]]
                rotulos.append(linha["rotulo"].lower())
            else:
                chave = str(linha["quem"])
                dados["dependentes"].setdefault(chave, {})[linha["campo"]] = \
                    aditivo["dependentes"][chave][linha["campo"]]
                nome = familia.filtered(lambda v, i=linha["quem"]: v.id == i).paciente_id.name
                rotulos.append("%s: %s" % (_primeiro(nome), linha["rotulo"].lower()))
        dados["rotulos"] = list(dict.fromkeys(rotulos))
        return dados

    def _gz_alteracao_frases(self, plano, limite, saem, entram, antes, depois):
        """O "o que vai acontecer" em palavras (plural certo e o nome de quem assina)."""
        frases = []
        if "aditivo" in plano:
            frases.append(_("Nasce o termo aditivo: o que muda vale quando o titular assina. Plano, "
                            "permanência, multa e data de adesão continuam os mesmos."))
        if plano.get("dados_livres"):
            frases.append(_("Endereço, sexo, grafia do nome e contato de dependente mudam na hora, "
                            "sem termo (fica o registro do antes e depois)."))
        quem = _primeiro(self.paciente_id.name) or _("o titular")
        if saem:
            frases.append(_("Sai do contrato quando %(t)s assinar: %(n)s.") % {
                "t": quem, "n": saem[0]} if len(saem) == 1
                else _("Saem do contrato quando %(t)s assinar: %(n)s.") % {
                    "t": quem, "n": ", ".join(saem)})
        if entram:
            frases.append(_("Entra no contrato quando %(t)s assinar: %(n)s.") % {
                "t": quem, "n": entram[0]} if len(entram) == 1
                else _("Entram no contrato quando %(t)s assinar: %(n)s.") % {
                    "t": quem, "n": ", ".join(entram)})
        if limite.get("trocas"):
            frases.append(_("Conta como troca: %(n)s (a família já usou %(u)s de %(m)s no "
                            "período).") % {"n": limite["trocas"],
                                            "u": limite.get("trocas_usadas", 0),
                                            "m": limite.get("trocas_max", 0)})
        if limite.get("a_mais"):
            frases.append(frase_troca_sem_vaga(
                limite.get("trocas_usadas", 0), limite.get("trocas_max", 0),
                self.sudo().plano_id.trocas_periodo_meses,
                self.sudo().plano_id.taxa_inclusao_dependente))
        if round(antes, 2) != round(depois, 2):
            frases.append(_("Mensalidade da família: de %(a)s para %(d)s.") % {
                "a": _moeda(antes), "d": _moeda(depois)})
        return frases

    def _gz_previa_cancelar(self, cancelar):
        """A prévia do cancelamento (sozinho): a multa de hoje (`gz_previa_cancelamento`, a conta
        do S2), os dependentes que saem junto e o termo. A execução fica na saída do balcão."""
        cancelar = cancelar if isinstance(cancelar, dict) else {}
        motivo = " ".join(str(cancelar.get("motivo") or "").split())[:200]
        if not motivo:
            raise UserError(_("Escreva o motivo do cancelamento."))
        vinculo = self
        s2 = vinculo.gz_previa_cancelamento()
        multa = s2["multa"] or 0.0
        convenio = vinculo.convenio_id
        antes = vinculo.gz_mensalidade_da_familia(vinculo.paciente_id, convenio).get("total") \
            or 0.0
        frases = [_("Nasce o termo de cancelamento: o contrato da família termina.")]
        frases.append(_("Multa por saída antecipada: %s.") % _moeda(multa) if multa
                      else _("Sem multa: %s.") % s2["sem_multa_porque"])
        if s2["dependentes"]:
            frases.append(_("Os dependentes saem junto: %s.") % ", ".join(
                _curtos(s2["dependentes"])))
        atos = classificar({"ativo": True}, {"cancelar": cancelar})["atos"]
        return {"avisos": [], "desfazer_saida": [], "termos": vinculo._gz_termos_dos_atos(atos),
                "resumo": [{"quem": "titular", "campo": "contrato", "rotulo": _("Contrato"),
                            "antes": _("Ativo"), "depois": _("Cancelado")}],
                "frases": frases, "mensalidade_antes": _moeda(antes),
                "mensalidade_depois": _moeda(0.0), "mensalidade_muda": bool(antes),
                "limite": {}, "multa": multa, "versao": vinculo._gz_alteracao_versao(),
                "plano": {"cancelar": {"motivo": motivo, "multa": multa}},
                "atos": atos, "bloqueios": [], "sem_termo": [],
                "precisa_assinar": alteracao_regra.precisa_assinar(atos),
                "custo": {"mensalidade_antes": antes, "mensalidade_depois": 0.0,
                          "taxa_inclusao": 0.0, "multa": multa}}

    @api.private
    def _gz_pessoas_com_cadastro(self, incluir):
        """C13: quem dos que ENTRAM já tem cadastro de paciente (pelo CPF; o arquivado também
        conta) — a quarentena deles é conferida na prévia pela conta da aprovação. A mesma busca do
        balcão (`editar._gz_novos_com_cadastro`)."""
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        digitos = set()
        for pessoa in incluir if isinstance(incluir, list) else []:
            cpf = so_digitos((pessoa or {}).get("cpf") if isinstance(pessoa, dict) else "")
            if len(cpf) == 11:
                digitos.add(cpf)
        if not digitos:
            return Partner.browse()
        Partner.flush_model(["vat", "is_paciente", "is_company"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE is_paciente = TRUE AND COALESCE(is_company, FALSE) = FALSE
               AND vat IS NOT NULL AND regexp_replace(vat, '\\D', '', 'g') IN %s""",
                            (tuple(digitos),))
        return Partner.browse([linha[0] for linha in self.env.cr.fetchall()])

    # ══ a aplicação ═══════════════════════════════════════════════════════════════════════════
    @api.private
    def _gz_aplicar_alteracao(self, mudancas, versao=None, origem=None):
        """Confere o papel (recepção ou administração), TRAVA as linhas da família, refaz a prévia
        e confere a `versao` (a da prévia; diferente → "o contrato mudou"). Devolve a prévia, com o
        `plano` para quem gera os termos (o balcão monta o pedido como hoje).

        T3 (D2, O3T3A): grava NA HORA a parte que não assina (`plano["dados_livres"]`,
        `_gz_aplicar_dados_livres`) — na mesma transação de quem chama: se o resto falhar depois
        (o termo, o pedido), o savepoint de quem chama desfaz também o dado livre. A prévia
        devolvida ganha `dados_livres_gravados` (o antes → depois gravado). `origem`: de onde veio
        (`ORIGENS`: balcão, site, backend) — vai no registro."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "_gz_aplicar_alteracao")
        self.ensure_one()
        vinculo = self.sudo()
        familia = vinculo | vinculo._gz_vinculos_familia(
            vinculo.paciente_id, vinculo.convenio_id, incluir_pendentes=True).sudo()
        vinculo._gz_travar_linhas(familia)
        previa = vinculo._gz_previa_alteracao(mudancas)
        if previa["erro"]:
            raise UserError(previa["erro"])
        if versao and versao != previa["versao"]:
            raise UserError(TEXTO_MUDOU_CONTRATO)
        previa["dados_livres_gravados"] = vinculo._gz_aplicar_dados_livres(
            previa["plano"], origem=origem) if alteracao_regra.D2_LIGADO else []
        return previa

    @api.private
    def _gz_aplicar_dados_livres(self, plano, origem=None):
        """D2 (T3, O3T3A): grava no cadastro o que muda SEM termo — o `plano["dados_livres"]` da
        prévia (linhas `{"quem", "campo", "antes", "depois"}`): do titular, endereço, sexo e a
        GRAFIA do nome; do dependente ativo da família, a grafia do nome e o contato. Pelo caminho
        de sistema (marca do servidor `gz_dado_livre`: a ficha do parceiro não registra de novo), e
        com o registro: o evento "Dado do cadastro corrigido (sem termo)" no vínculo do titular,
        com o antes → depois (`gz_mudancas`, só gestor e administrador leem), e a nota na ficha do
        titular (só os rótulos, sem os valores). Confere de novo cada linha (campo da lista, nome
        só de grafia, pessoa da família): plano forjado não grava. Devolve o `gz_mudancas`."""
        self.ensure_one()
        linhas = (plano or {}).get("dados_livres") if isinstance(plano, dict) else None
        if not linhas:
            return []
        vinculo = self.sudo()
        titular = vinculo.paciente_id
        familia = vinculo._gz_vinculos_familia(titular, vinculo.convenio_id).sudo()
        por_id = {dep.id: dep.paciente_id for dep in familia}
        gravar, rotulos = {}, []
        for linha in linhas if isinstance(linhas, list) else []:
            linha = linha if isinstance(linha, dict) else {}
            quem, campo = linha.get("quem"), linha.get("campo")
            if quem == "titular":
                pessoa, lista = titular, CAMPOS_LIVRES_GRAVAR["titular"]
            else:
                try:
                    pessoa = por_id.get(int(quem))
                except (TypeError, ValueError):
                    pessoa = None
                lista = CAMPOS_LIVRES_GRAVAR["dependente"]
                if not pessoa:
                    raise UserError(TEXTO_DEPENDENTE_FORA)
            if campo not in lista:
                raise UserError(_("O campo \"%s\" não muda sem termo.") % campo)
            valor = linha.get("depois")
            if campo == "state_id":
                valor = normal("state_id", valor)
            elif isinstance(valor, str):
                valor = " ".join(valor.split()) or False
            else:
                valor = valor or False
            if campo == "name" and not alteracao_regra.e_grafia(pessoa.name, valor):
                raise UserError(_("O nome só muda sem termo quando é a grafia (acentos, "
                                  "maiúsculas e espaços)."))
            gravar.setdefault(pessoa, {})[campo] = valor
            rotulo = ROTULOS.get(campo, campo).lower()
            rotulos.append(rotulo if pessoa == titular
                           else "%s: %s" % (_primeiro(pessoa.name), rotulo))
        antes = {pessoa: {c: _valor_json(pessoa, c) for c in valores}
                 for pessoa, valores in gravar.items()}
        for pessoa, valores in gravar.items():
            pessoa.with_context(gz_dado_livre=MARCA).write(valores)
        mudancas = [{"paciente_id": pessoa.id, "campo": campo, "antes": valor,
                     "depois": _valor_json(pessoa, campo)}
                    for pessoa, valores in antes.items() for campo, valor in valores.items()]
        mudancas = [m for m in mudancas if m["antes"] != m["depois"]]
        if not mudancas:
            return []
        resumo = ", ".join(dict.fromkeys(rotulos))
        onde = ORIGENS.get(origem) or origem or _("sistema")
        vinculo._gz_evento("correcao", motivo=(_("Sem termo (D2), por %(u)s — %(o)s: %(r)s.") % {
            "u": self.env.user.name, "o": onde, "r": resumo})[:500],
            extra={"gz_mudancas": mudancas})
        titular.with_context(gz_registro_clinico=True).message_post(
            body=Markup(_("✏️ <b>Dados do cadastro atualizados sem termo</b> (%(o)s, por "
                          "%(u)s): %(r)s. Fica o registro do antes e depois no histórico do "
                          "contrato; plano, permanência e multa não mudam.")) % {
                "o": onde, "u": self.env.user.name, "r": resumo},
            subtype_xmlid="mail.mt_note")
        return mudancas
