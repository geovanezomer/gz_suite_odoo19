# -*- coding: utf-8 -*-
"""**O que precisa assinar** (onda 3 do ciclo do contrato, T1-A, 25/11/2026): a regra PURA da
alteração do contrato — sem `env`, sem banco, testável sozinha (`tests/test_o3_regra_pura.py`).

`classificar(antes, mudancas, historico)` diz, campo a campo, que ATO cada mudança é e se ele
precisa da assinatura do titular. Quem lê o banco e monta `antes` é o vínculo
(`alteracao_contrato.py`, `_gz_alteracao_antes`); quem diz que TERMO cada ato gera é a ponte
`gz_contratos_clinica` (`_gz_termos_dos_atos`).

Os atos (`tipo`):

* `dado_livre` — endereço sem trocar a UC, sexo, a GRAFIA do nome e o CONTATO do dependente
  (celular, e-mail) (D2). Só não assina com `D2_LIGADO` (ligado no T3, O3T3A, 25/11/2026); no
  T1-T2 continuava no aditivo (a "fotografia" do balcão). O contato do TITULAR não é ato: só pelo
  "Atualizar contato" (código no contato novo);
* `correcao` — um campo de identidade (nome, nascimento, CPF) ou a filiação do dependente
  (decisão (a) do coordenador: a filiação está impressa no termo, assina);
* `troca_uc` — a família inteira para outra UC do mesmo convênio (aditivo, bloco `uc`);
* `exclusao`, `inclusao`, `troca_dependente` (deduzida de um "sai" com um "entra" na mesma
  alteração: no 19 o "Trocar por outra pessoa" é exclusão + inclusão no mesmo formulário);
* `cancelamento`.

Os recusados vão para `bloqueios`, com a PORTA certa: `troca_pessoa` (≥2 campos de identidade do
mesmo dependente, somando os do histórico de 12 meses) → "Trocar por outra pessoa"; `cpf_titular`
→ só o gestor; `troca_convenio` → gestor (D1); `readesao` (contrato encerrado) → "Contrato novo"
(D6).

**Grafia** (decisão (b) do coordenador, 24/11): o MESMO texto depois de tirar acentos, maiúsculas e
minúsculas e espaços. Nome abreviado, conectivo a mais ou a menos, hífen, letra trocada — qualquer
outra mudança — é `correcao`, com assinatura. (O `tokens_do_nome` do `uc.py` NÃO serve aqui: ele
descarta as palavras de uma letra e os conectivos — "Ana M Silva" daria igual a "Ana Silva" — e
devolve um conjunto, sem ordem.)
"""
import unicodedata

from .uc import so_digitos

#: T3 (D2, O3T3A 25/11/2026): o dado livre deixa de assinar — muda na hora, com o registro do antes
#: e depois (`_gz_aplicar_dados_livres`). No T1-T2 era falso: tudo continuava no aditivo.
D2_LIGADO = True

#: os campos que dizem QUEM a pessoa é: dois deles mudando juntos (no mesmo dependente, somando os
#: últimos 12 meses) = outra pessoa
CAMPOS_IDENTIDADE = ("name", "data_nascimento", "vat")
#: o que o titular muda sem termo quando o D2 estiver ligado (o e-mail e o celular são contato: só
#: pelo "Atualizar contato")
CAMPOS_LIVRES_TITULAR = ("sexo", "zip", "street", "street2", "city", "state_id")
#: a ordem em que os campos aparecem nos atos (a do formulário e do termo)
ORDEM_CAMPOS = ("name", "data_nascimento", "vat", "sexo", "zip", "street", "street2", "city",
                "state_id", "gz_nome_mae", "gz_nome_pai", "phone", "email")
#: campos de contato: não são ato da alteração do TITULAR (o "Atualizar contato" é a porta)
CAMPOS_CONTATO = ("email", "phone", "mobile")
#: o contato do DEPENDENTE é dado livre (D2: "contato de dependente — sem assinatura, com registro")
CAMPOS_CONTATO_DEPENDENTE = ("phone", "email")

TIPOS_ATO = ("dado_livre", "correcao", "troca_uc", "exclusao", "inclusao", "troca_dependente",
             "cancelamento")
TIPOS_BLOQUEIO = ("troca_pessoa", "cpf_titular", "troca_convenio", "readesao")
#: para onde cada recusa manda a recepcionista
PORTAS = {"troca_pessoa": "trocar_pessoa", "cpf_titular": "gestor", "troca_convenio": "gestor",
          "readesao": "contrato_novo"}


def normal(campo, valor):
    """O valor para COMPARAR (não para gravar): o CPF e o CEP pelos dígitos, a data pelo texto ISO,
    a UF pelo id, o texto sem espaços a mais. Aceita o nome do campo do parceiro (`vat`) e o do
    formulário do balcão (`cpf`), como o `_normal` do `editar.py`."""
    if campo in ("vat", "cpf"):
        return so_digitos(valor if isinstance(valor, str) else "")
    if campo in ("zip", "phone", "mobile"):
        return so_digitos(valor if isinstance(valor, str) else "")
    if campo == "email":
        return "".join(str(valor or "").split()).lower()
    if campo == "data_nascimento":
        return str(valor or "")[:10]
    if campo == "state_id":
        if hasattr(valor, "id"):
            return valor.id or False
        try:
            return int(valor) if valor else False
        except (TypeError, ValueError):
            return False
    return " ".join(str(valor or "").split())


def mudou(campo, antes, depois):
    return normal(campo, antes) != normal(campo, depois)


def _sem_acento(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c))


def grafia_chave(nome):
    """O nome sem acentos, sem diferença de maiúsculas/minúsculas e sem espaços."""
    return "".join(_sem_acento(str(nome or "")).casefold().split())


def e_grafia(antes, depois):
    """A mudança de nome é só de GRAFIA (acento, caixa, espaço)? Nome vazio de um lado não é."""
    if not normal("name", antes) or not normal("name", depois):
        return False
    return mudou("name", antes, depois) and grafia_chave(antes) == grafia_chave(depois)


def cpf_completo(valor):
    return len(so_digitos(valor if isinstance(valor, str) else "")) == 11


def _ordenar(campos):
    return sorted(campos, key=lambda c: (ORDEM_CAMPOS.index(c) if c in ORDEM_CAMPOS
                                         else len(ORDEM_CAMPOS), c))


def _ato(tipo, quem, campos=(), **extra):
    assina = tipo != "dado_livre" or not D2_LIGADO
    return dict({"tipo": tipo, "quem": quem, "campos": list(campos), "assina": assina}, **extra)


def _bloqueio(tipo, quem, campos=()):
    return {"tipo": tipo, "quem": quem, "campos": list(campos), "porta": PORTAS[tipo]}


def _vid(chave):
    """O id do vínculo como inteiro, quando dá (as chaves chegam como texto do JSON)."""
    try:
        return int(chave)
    except (TypeError, ValueError):
        return chave


def _chaves_ordenadas(dicionario):
    return sorted((dicionario or {}).keys(), key=lambda c: (not isinstance(_vid(c), int),
                                                            _vid(c) if isinstance(_vid(c), int)
                                                            else 0, str(c)))


def classificar(antes, mudancas, historico=None):
    """Os atos da alteração e o que é recusado. Nada aqui lê o banco.

    `antes`: {"titular": {campo: valor}, "uc": str, "cooperativa": bool, "ativo": bool (opcional;
    False = contrato encerrado), "dependentes": {vid: {campo: valor, "cpf_completo": bool}}}.
    `mudancas`: {"titular": {campo: valor}, "uc": str, "dependentes": {vid: {campo: valor}},
    "excluir": {vid: motivo}, "incluir": [pessoa], "cancelar": {...}, "convenio": ...}; campo
    igual ao de antes não conta.
    `historico`: {vid: set(campos de identidade mudados nos últimos 12 meses)}.

    Devolve {"atos": [{"tipo", "quem", "campos", "assina"(, "indice")}],
             "bloqueios": [{"tipo", "quem", "campos", "porta"}]}."""
    antes = antes if isinstance(antes, dict) else {}
    mudancas = mudancas if isinstance(mudancas, dict) else {}
    historico = historico if isinstance(historico, dict) else {}
    atos, bloqueios = [], []
    if antes.get("ativo") is False:
        # contrato encerrado: nada se altera nele — readesão é linha nova (D6)
        return {"atos": [], "bloqueios": [_bloqueio("readesao", "titular")]}
    if mudancas.get("convenio"):
        bloqueios.append(_bloqueio("troca_convenio", "titular", ["convenio"]))
    if mudancas.get("cancelar"):
        atos.append(_ato("cancelamento", "titular"))

    # ── o titular ────────────────────────────────────────────────────
    tit_antes = antes.get("titular") if isinstance(antes.get("titular"), dict) else {}
    tit_pedido = mudancas.get("titular") if isinstance(mudancas.get("titular"), dict) else {}
    livres, correcao = [], []
    for campo in _ordenar([c for c in tit_pedido if c not in CAMPOS_CONTATO]):
        if not mudou(campo, tit_antes.get(campo), tit_pedido[campo]):
            continue
        if campo == "vat":
            bloqueios.append(_bloqueio("cpf_titular", "titular", ["vat"]))
        elif campo in CAMPOS_LIVRES_TITULAR or (
                campo == "name" and e_grafia(tit_antes.get(campo), tit_pedido[campo])):
            livres.append(campo)
        else:
            correcao.append(campo)
    if correcao:
        atos.append(_ato("correcao", "titular", correcao))
    if livres:
        atos.append(_ato("dado_livre", "titular", livres))

    # ── a UC (a família inteira) ─────────────────────────────────────
    uc = mudancas.get("uc")
    if isinstance(uc, str) and uc.strip() and so_digitos(uc) != so_digitos(antes.get("uc") or ""):
        atos.append(_ato("troca_uc", "titular", ["uc"]))

    # ── os dependentes: correção, troca de pessoa ────────────────────
    excluir = mudancas.get("excluir") if isinstance(mudancas.get("excluir"), dict) else {}
    saem = {str(c) for c in excluir}
    deps_antes = antes.get("dependentes") if isinstance(antes.get("dependentes"), dict) else {}
    deps_antes = {str(c): v for c, v in deps_antes.items()}
    deps_pedido = mudancas.get("dependentes") if isinstance(
        mudancas.get("dependentes"), dict) else {}
    hist = {str(c): set(v or ()) for c, v in historico.items()}
    for chave in _chaves_ordenadas(deps_pedido):
        if str(chave) in saem or not isinstance(deps_pedido[chave], dict):
            continue
        quem = _vid(chave)
        d_antes = deps_antes.get(str(chave)) or {}
        completo = d_antes["cpf_completo"] if "cpf_completo" in d_antes \
            else cpf_completo(d_antes.get("vat"))
        pedido = deps_pedido[chave]
        mudaram = _ordenar([c for c in pedido if c not in CAMPOS_CONTATO and c != "cpf_completo"
                            and mudou(c, d_antes.get(c), pedido[c])])
        # D2: o contato do dependente (celular, e-mail) é dado livre — sem o D2, fica de fora,
        # como no T1-T2
        contato = [c for c in CAMPOS_CONTATO_DEPENDENTE if D2_LIGADO and c in pedido
                   and mudou(c, d_antes.get(c), pedido[c])]
        if not mudaram and not contato:
            continue
        grafia = "name" in mudaram and e_grafia(d_antes.get("name"), pedido["name"])
        identidade = [c for c in mudaram if c in CAMPOS_IDENTIDADE
                      and (c != "vat" or completo)
                      and not (c == "name" and grafia and D2_LIGADO)]
        somados = set(identidade) | (hist.get(str(chave), set()) & set(CAMPOS_IDENTIDADE))
        if len(somados) >= 2:
            bloqueios.append(_bloqueio("troca_pessoa", quem, _ordenar(somados)))
            continue
        livres = (["name"] if grafia else []) + contato
        correcao = [c for c in mudaram if c not in livres]
        if correcao:
            atos.append(_ato("correcao", quem, correcao))
        if livres:
            atos.append(_ato("dado_livre", quem, livres))

    # ── quem sai e quem entra (um "sai" com um "entra" = troca de dependente) ──
    incluir = mudancas.get("incluir") if isinstance(mudancas.get("incluir"), list) else []
    ordem_saem = _chaves_ordenadas(excluir)
    pares = min(len(ordem_saem), len(incluir))
    for posicao, chave in enumerate(ordem_saem):
        if posicao < pares:
            atos.append(_ato("troca_dependente", _vid(chave), indice=posicao))
        else:
            atos.append(_ato("exclusao", _vid(chave)))
    for posicao in range(pares, len(incluir)):
        atos.append(_ato("inclusao", "novo", indice=posicao))
    return {"atos": atos, "bloqueios": bloqueios}


def precisa_assinar(atos):
    return any(ato.get("assina") for ato in atos or ())


def atos_sem_termo(atos):
    return [ato for ato in atos or () if not ato.get("assina")]
