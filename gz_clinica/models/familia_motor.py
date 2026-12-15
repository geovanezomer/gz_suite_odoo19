# -*- coding: utf-8 -*-
"""O MOTOR DE FAMÍLIA — a porta única (obra ARQ, F3; desenho `05_desenho_motor.md`, aprovado pelo
dono em 05/12/2026; revisão `06_revisao_desenho.md`).

Princípio do dono (05/12, 16:00): **um motor só; todo canal só coleta dados e chama o motor;
nenhuma regra de família fora dele; mesma pergunta, mesmo texto, mesma prévia e mesmo resultado em
qualquer canal.**

Três entradas (API em Python, `@api.private` — não RPC)::

    Familia = env["gz.clinica.familia"]
    ator = Ator.interno(env.user)                       # `familia_ator.py`
    Familia.acoes(vinculo, ator)                        # o que se pode fazer nesta linha
    previa = Familia.previa("excluir", vinculo, ator, dados)          # nada é gravado
    Familia.efetivar("excluir", vinculo, ator, dados, versao=previa["versao"],
                     chave=previa["chave"])

**E1 — forma nova AO LADO.** Cada ação DELEGA à função que já é a dona da regra hoje (a prévia e o
efeito de sempre: `_gz_previa_saida`/`gz_tirar_dependente`, `gz_mudar_titular`,
`gz_cancelar_contrato`, `gz_transferir_titularidade`, `gz_desfazer_saida`…): o motor CHAMA a regra
existente, não a copia. O que o motor acrescenta é o que não tinha dono único:

* o contrato da prévia e do resultado (todos os campos, sempre — §1.4/§1.7);
* a autorização nas três portas, ANTES de qualquer `sudo` (REV-1): papel pelo `Ator` (o `env.su`
  não conta), unidade, escopo do público — "não existe" e "não é seu" devolvem o MESMO dicionário;
* a trava da família com espera de 5 s (D1: `familia_ocupada`), a versão (o contrato que a prévia
  viu) e a chave contra o clique duplo (D4: `gz.clinica.ato`, só para resultado `ok=True`, REV-3);
* a recusa devolvida (`ok=False`, nada gravado) em vez de levantada — o efeito roda num savepoint;
* o canal no histórico (`gz.clinica.vinculo.evento.canal`).

Os canais migram um a um (E4–E6); as prévias de hoje saem na E7.
"""
import hashlib
import json
import re
import logging
import uuid

import psycopg2.errors

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade
from odoo.addons.gz_base.models.gz_extensao import gz_despacho

from . import familia_frases as frases
from .familia_ator import CANAIS, Ator
from .familia_trava import ESPERA_TRAVA_FAMILIA, TRAVA_FAMILIA
from .gz_marcas import MARCA
from .vinculo_contrato import MARCA_DIA_DO_PEDIDO, MARCA_ISENCAO

_logger = logging.getLogger(__name__)

#: a chave de contexto em que o motor põe o `Ator` (o evento lê o canal; só o servidor a põe — um
#: objeto Python não vem de RPC)
CHAVE_ATOR = "gz_motor_ator"
#: a versão de quem não mostrou prévia (termo assinado, rotina, migração, testes)
SEM_PREVIA = "sem_previa"
#: BUG-1 (C2): a chave que um canal pode mandar — a da prévia (`uuid4().hex`, 32 hexadecimais)
CHAVE_DO_CANAL = re.compile(r"^[0-9a-f]{32}$")

#: Os papéis: "recepcao" ⊂ "gestor" ⊂ "admin" (o administrador do sistema, D6); o termo assinado e
#: o sistema têm papel próprio.
PAPEIS_DO_GRUPO = (
    ("base.group_system", {"recepcao", "gestor", "admin"}),
    ("gz_clinica.group_gestor", {"recepcao", "gestor"}),
    ("gz_clinica.group_recepcao", {"recepcao"}),
)
#: a recusa de quem não tem o papel (o menor papel exigido diz quem procurar)
RECUSA_DO_PAPEL = (("recepcao", "so_recepcao"), ("gestor", "so_gestor"),
                   ("admin", "so_admin"), ("sistema", "so_sistema"))


def _dependente_ativo(v):
    return v.tipo_titularidade == "dependente" and v.ativo


def _dependente_que_saiu(v):
    return v.tipo_titularidade == "dependente" and not v.ativo and not v.aguardando_aprovacao


def _titular_ativo(v):
    return v.tipo_titularidade == "titular" and v.ativo


def _titular_encerrado(v):
    return v.tipo_titularidade == "titular" and not v.ativo and not v.aguardando_aprovacao


def _sem_linha(v):
    return True


#: O CATÁLOGO (§2.2): código → rótulo, a linha em que vale, os papéis que levam ao efeito, e se o
#: efeito espera um termo assinado (a etapa "termo"). `papeis` inclui "termo"/"sistema" quando o
#: termo assinado ou a rotina fazem o efeito.
CATALOGO = {
    "excluir": {"rotulo": "Tirar do contrato", "linha": _dependente_ativo,
                "papeis": ("recepcao", "termo", "sistema"), "termo": True},
    "sair_proprio": {"rotulo": "Sair do convênio (assinado por ele)", "linha": _dependente_ativo,
                     "papeis": ("recepcao", "termo", "sistema"), "termo": True},
    "virar_titular": {"rotulo": "Sair para ter o próprio contrato", "linha": _dependente_ativo,
                      "papeis": ("recepcao", "termo", "sistema"), "termo": True},
    "mudar_titular": {"rotulo": "Mudar de titular", "linha": _dependente_ativo,
                      "papeis": ("recepcao", "sistema"), "termo": False},
    "incluir": {"rotulo": "Incluir dependente", "linha": _titular_ativo,
                "papeis": ("recepcao", "termo", "sistema"), "termo": True},
    # E5 (etapa 3): o "Editar contrato" — dados (aditivo), UC, quem sai e quem entra NUM pedido
    # (a troca no mesmo termo, S2d/e). A regra é a da alteração do núcleo (`_gz_previa_alteracao`
    # / `_gz_aplicar_alteracao`); o pedido e os termos, do dono do pedido (o balcão)
    "alterar": {"rotulo": "Editar contrato", "linha": _titular_ativo,
                "papeis": ("recepcao", "sistema"), "termo": True},
    "cancelar": {"rotulo": "Cancelar contrato", "linha": _titular_ativo,
                 "papeis": ("recepcao", "termo", "sistema"), "termo": False},
    "transferir": {"rotulo": "Transferir titularidade", "linha": _titular_ativo,
                   "papeis": ("gestor", "sistema"), "termo": False},
    "desfazer_saida": {"rotulo": "Desfazer a saída", "linha": _dependente_que_saiu,
                       "papeis": ("gestor", "sistema"), "termo": False},
    "desfazer_cancelamento": {"rotulo": "Desfazer cancelamento", "linha": _titular_encerrado,
                              "papeis": ("admin", "sistema"), "termo": False},
    # a carga de um vínculo pelo sistema (migração, fábrica de testes): o `create` de sempre, com
    # as regras do modelo — nenhuma pessoa a usa (D3: importação proibida)
    "carregar": {"rotulo": "Carga pelo sistema", "linha": _sem_linha,
                 "papeis": ("sistema",), "termo": False},
}


class GzClinicaVinculoEventoCanal(models.Model):
    """O evento do histórico guarda de que canal veio a ação (o `Ator` que o motor pôs)."""
    _inherit = "gz.clinica.vinculo.evento"

    canal = fields.Selection(
        [(c, c) for c in CANAIS], string="Canal", readonly=True,
        help="De onde veio a ação que gravou este evento, quando passou pelo motor de família "
             "(backend, balcão, site, portal, termo, rotina…). Vazio: gravado fora do motor.")

    @api.model_create_multi
    def create(self, vals_list):
        ator = self.env.context.get(CHAVE_ATOR)
        if isinstance(ator, Ator):
            for vals in vals_list:
                vals.setdefault("canal", ator.canal)
        return super().create(vals_list)


class GzClinicaFamilia(models.AbstractModel):
    _name = "gz.clinica.familia"
    _description = "Motor de família (incluir, excluir, mudar titular, cancelar, transferir…)"

    # ══ as três portas ════════════════════════════════════════════════════════════════════════
    @api.private
    def acoes(self, vinculo, ator):
        """-> [{"acao", "rotulo", "pode", "porque", "papel", "recusa"}]: o que se pode fazer nesta
        linha, por este ator. Fora do escopo: []. Não grava."""
        if self._motor_autorizar(None, vinculo, ator, so_leitura=True):
            return []
        v = vinculo.sudo()
        lista = []
        for codigo, item in CATALOGO.items():
            if codigo == "carregar" or not item["linha"](v):
                continue
            nao = self._motor_papel(codigo, ator)
            lista.append({"acao": codigo, "rotulo": item["rotulo"], "pode": not nao,
                          "porque": nao["texto"] if nao else "",
                          "papel": self._motor_papel_exigido(codigo), "recusa": nao})
        return lista

    @api.private
    def previa(self, acao, vinculo, ator, dados=None):
        """-> o contrato da prévia (§1.4): todos os campos, sempre. Não grava."""
        dados = dados if isinstance(dados, dict) else {}
        previa = self._motor_previa_vazia(acao)
        if acao not in CATALOGO:
            return dict(previa, pode=False, recusa=frases.recusa("acao_desconhecida"))
        nao = self._motor_autorizar(acao, vinculo, ator, so_leitura=True, dados=dados)
        if nao:
            return dict(previa, pode=False, recusa=nao)
        v = vinculo.sudo()
        if acao != "carregar" and not self._motor_linha_vale(acao, v, ator):
            codigo = "nao_se_aplica_%s" % acao
            recusa = frases.recusa(codigo) if codigo in frases.RECUSAS else frases.recusa(
                "nao_se_aplica", acao=CATALOGO[acao]["rotulo"])
            return dict(previa, pode=False, recusa=dict(recusa, codigo="nao_se_aplica"))
        previa["dia"] = self._motor_hoje(v)
        previa["papel_exigido"] = self._motor_papel_exigido(acao)
        nao = self._motor_papel(acao, ator)
        if nao:
            return dict(previa, pode=False, recusa=nao)
        previa["etapa_final"] = self._motor_etapa(acao, ator, dados)
        parte = getattr(self, "_acao_%s_previa" % acao)(v, ator, dados, previa["dia"])
        previa.update(parte)
        if previa.get("recusa"):
            previa["pode"] = False
        previa["versao"] = self._motor_versao(acao, v, dados, previa["dia"])
        previa["texto"] = " · ".join(f for f in previa["frases"] if f)
        return previa

    @api.private
    def efetivar(self, acao, vinculo, ator, dados=None, versao=None, chave=None):
        """-> o contrato do resultado (§1.7). A ordem (§1.3): autorizar → a chave (só lê) → travar
        → refazer a prévia e conferir a versão → recusa sem gravar → o efeito (num savepoint: a
        regra que recusa no meio desfaz tudo e volta `ok=False`) → gravar a chave (só `ok=True`)."""
        dados = dados if isinstance(dados, dict) else {}
        resultado = self._motor_resultado_vazio(acao)
        if acao not in CATALOGO:
            return dict(resultado, recusa=frases.recusa("acao_desconhecida"))
        nao = self._motor_autorizar(acao, vinculo, ator, so_leitura=False, dados=dados)
        if nao:
            return dict(resultado, recusa=nao)
        automatico = ator.tipo in ("termo", "sistema")
        if not automatico and (not chave or not versao):
            return dict(resultado, recusa=frases.recusa("chave_faltando"))
        # BUG-1 (revisão da F3, C2): a chave do TERMO vem do próprio termo — o canal não a escolhe
        # nem a prevê; a do canal é a da prévia (`uuid4().hex`) e nunca o prefixo reservado
        if ator.tipo == "termo":
            chave = "termo:%s:%s" % (ator.contrato.id, vinculo.id)
        elif chave and (str(chave).startswith("termo:") or (
                ator.tipo != "sistema" and not CHAVE_DO_CANAL.match(str(chave)))):
            return dict(resultado, recusa=frases.recusa("chave_invalida"))
        Ato = self.env["gz.clinica.ato"].sudo()
        if chave:
            gravado = Ato._gz_ler(chave, acao, vinculo.id)
            if gravado is False:
                # a chave é de OUTRO ato (outra ação ou outro vínculo): nunca o resultado dele
                return dict(resultado, recusa=frases.recusa("chave_invalida"))
            if gravado:
                return dict(gravado, repetido=True)
        v = vinculo.sudo()
        if acao != "carregar":
            ocupada = self._motor_travar(self._motor_ancoras(acao, v, dados), ator)
            if ocupada:
                return dict(resultado, recusa=ocupada)
        previa = self.previa(acao, vinculo, ator, dados)
        if not previa["pode"]:
            return dict(resultado, recusa=previa["recusa"], frases=previa["frases"])
        if versao and versao != SEM_PREVIA and versao != previa["versao"]:
            return dict(resultado, recusa=frases.recusa("contrato_mudou"))
        confirmadas = set(dados.get("confirmado") or ())
        for pedida in previa["confirmacoes"]:
            if pedida["chave"] not in confirmadas:
                return dict(resultado, recusa=frases.recusa(
                    "confirmacao_faltando", pergunta=pedida["pergunta"]))
        resultado.update(etapa=previa["etapa_final"], efetivo_em=previa["efetivo_em"],
                         frases=previa["frases"])
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        antes = Evento.search([], order="id desc", limit=1).id or 0
        canal_env = self.with_context(**{CHAVE_ATOR: ator})
        efeito = getattr(canal_env, "_acao_%s_efeito" % acao)
        if ator.tipo == "sistema":
            # a rotina e a carga deixam o erro subir (a rotina marca "falhou"; o teste vê o erro)
            parte = efeito(vinculo.with_env(canal_env.env), ator, dados, previa)
        else:
            try:
                with self.env.cr.savepoint():
                    parte = efeito(vinculo.with_env(canal_env.env), ator, dados, previa)
            except (UserError, ValidationError, AccessError) as erro:
                texto = erro.args[0] if erro.args else str(erro)
                return dict(self._motor_resultado_vazio(acao),
                            recusa=frases.recusa_da_regra(texto))
        resultado.update(parte or {})
        if parte and parte.get("recusa"):
            return dict(self._motor_resultado_vazio(acao), recusa=parte["recusa"])
        resultado["ok"] = True
        resultado["evento_ids"] = Evento.search([("id", ">", antes)], order="id").ids
        self._gz_motor_depois(acao, vinculo, ator, dados, resultado)
        resultado["texto"] = frases.texto_resultado(resultado)
        if chave and not chave.startswith("teste:"):
            Ato._gz_gravar(chave, acao, v.id, ator.canal, resultado)
        return resultado

    # ══ contrato ══════════════════════════════════════════════════════════════════════════════
    def _motor_previa_vazia(self, acao):
        return {
            "acao": acao, "pode": True, "recusa": None, "papel_exigido": "",
            "etapa_final": "efeito", "efetivo_em": "agora", "dia": False,
            "quem_sai": [], "quem_entra": [], "quem_assina": [], "termos": [],
            "multa": {"valor": 0.0, "meses": 0, "isenta": False, "porque": "",
                      "a_conferir": False, "pessoas": []},
            "mensalidade": {"antes": 0.0, "depois": 0.0, "muda": False},
            "taxa": {"valor": 0.0, "onde": ""},
            "troca": {"gasta": 0, "usadas": 0, "max": 0, "restam": 0, "periodo_meses": 0},
            "quarentena": {"dias": 0, "volta_em": False},
            "limite": {"max": 0, "ficariam": 0},
            "consultas": {"quantas": 0, "proxima": False, "destino": ""},
            "encerra_junto": [], "avisos": [],
            "desfazer": {"caminho": "", "quem": "", "prazo": ""},
            "confirmacoes": [], "versao": "", "chave": uuid.uuid4().hex,
            "frases": [], "texto": "",
        }

    def _motor_resultado_vazio(self, acao):
        return {"ok": False, "acao": acao, "recusa": None, "repetido": False, "etapa": "",
                "efetivo_em": "", "pedido_id": False, "termo_ids": [], "evento_ids": [],
                "vinculo_ids": [], "avisos": [], "proximo_passo": "", "frases": [], "texto": ""}

    # ══ quem pode ═════════════════════════════════════════════════════════════════════════════
    @gz_despacho
    def _gz_ator_papeis(self, ator):
        """Os papéis do `ator` (§1.2): pelos grupos do usuário interno (o administrador do sistema
        tem todos, D6), "recepcao" para o balcão (o `gz_portal_recepcao` confere quem é), o do
        titular no público, e o próprio no termo e no sistema. `env.su` NÃO conta."""
        if ator.tipo == "interno":
            usuario = ator.usuario
            for grupo, papeis in PAPEIS_DO_GRUPO:
                if usuario.has_group(grupo):
                    return set(papeis)
            return set()
        return {"balcao": {"recepcao"}, "publico": {"titular_portal"},
                "termo": {"termo"}, "sistema": {"sistema"}}.get(ator.tipo, set())

    @api.private
    def _gz_pode_isentar_multa(self, ator):
        """REAUD-5 (C3): A REGRA ÚNICA de quem isenta a multa por decisão própria — o gestor da
        unidade (ou o administrador do sistema), pelo papel do `ator` lido do banco
        (`_gz_ator_papeis`; `env.su` não conta); o sistema; e o termo assinado, que só leva a
        isenção que o gestor já deu ao gerá-lo (Q-C). O `_gz_pode_isentar` do vínculo (o
        cancelamento, a adesão) e a tela do balcão chamam esta."""
        if not isinstance(ator, Ator):
            return False
        return ator.tipo == "termo" or bool({"gestor", "sistema"} & self._gz_ator_papeis(ator))

    def _motor_papel_exigido(self, acao):
        papeis = CATALOGO[acao]["papeis"]
        for papel, _codigo in RECUSA_DO_PAPEL:
            if papel in papeis:
                return papel
        return papeis[0]

    def _motor_papel(self, acao, ator):
        """A recusa por papel (o menor papel exigido diz quem procurar), ou None."""
        if set(CATALOGO[acao]["papeis"]) & self._gz_ator_papeis(ator):
            return None
        exigido = self._motor_papel_exigido(acao)
        return frases.recusa(dict(RECUSA_DO_PAPEL).get(exigido, "so_gestor"))

    def _motor_autorizar(self, acao, vinculo, ator, so_leitura=True, dados=None):
        """REV-1: a 1ª linha das três portas, antes de qualquer `sudo`. Fora do escopo → a recusa
        neutra `nao_encontrado` (a mesma, byte a byte, para "não existe" e "não é seu"). Com
        `so_leitura=False`, confere também o papel do efeito. REAUD-4 (C3): o OUTRO vínculo que a
        ação lê (`dados["novo_id"]`: o novo titular, quem recebe a família) passa pelo MESMO
        escopo, antes de qualquer leitura — a recusa e a prévia nunca dizem nomes, dívida ou
        mensalidade de uma família fora do alcance de quem pede."""
        if not isinstance(ator, Ator):
            return frases.recusa("nao_encontrado")
        if acao == "carregar":
            return None if ator.tipo == "sistema" else frases.recusa("so_sistema")
        if not vinculo or len(vinculo) != 1 or not vinculo.sudo().exists():
            return frases.recusa("nao_encontrado")
        if not self._motor_no_escopo(vinculo, ator, acao):
            return frases.recusa("nao_encontrado")
        novo = self._motor_novo(dados)
        if novo and not self._motor_no_escopo(novo, ator, acao):
            return frases.recusa("nao_encontrado")
        if not so_leitura and acao:
            return self._motor_papel(acao, ator)
        return None

    def _motor_no_escopo(self, vinculo, ator, acao=None):
        v = vinculo.sudo()
        unidade = v.convenio_id.convenio_company_id
        if ator.tipo == "interno":
            try:
                vinculo.with_user(ator.usuario).check_access("read")
            except AccessError:
                return False
            return not unidade or unidade in (ator.unidades or ator.usuario.company_ids)
        if ator.tipo == "balcao":
            return not unidade or unidade in (ator.unidades or self.env["res.company"])
        if ator.tipo == "publico":
            titular = ator.escopo
            return bool(titular) and titular in (v.paciente_id | v.titular_id)
        if ator.tipo == "termo":
            # BUG-5 (C2): o termo autoriza só a ação DELE (§1.3: `efeito == acao`)
            return bool(self._gz_motor_termo_autoriza(ator.contrato, v, acao=acao))
        return ator.tipo == "sistema"

    @gz_despacho
    def _gz_motor_prova(self, prova, canal):
        """REV-1: quem valida a prova do público — {"titular_id", "acoes"} ou {}. Cada módulo dono
        da prova a confere (a sessão do portal, o token do pedido, o link do termo). Sem dono, a
        prova não vale (o ator fica sem escopo)."""
        return {}

    @gz_despacho
    def _gz_motor_termo_autoriza(self, contrato, vinculo, acao=None):
        """O termo `contrato` (assinado) faz efeito nesta família? O módulo dos termos responde
        (E3); sem ele, nenhum termo faz efeito pelo motor."""
        return False

    @gz_despacho
    def _gz_motor_gerar_termo(self, acao, vinculo, dados):
        """O termo da `acao` para assinar (a etapa "termo" da recepção). Devolve o `gz.contrato`
        ou levanta a recusa. O módulo dos termos implementa cada ação; aqui, só a que já tem
        despacho no núcleo (Q57: a saída do dependente, `_gz_pedir_saida_por_termo` — uma por
        pessoa, também as de `dados["junto"]`). "incluir" e "alterar" nascem do PEDIDO (R1: o
        pedido de inclusão do balcão, o mesmo do "Editar contrato"), que o dono do pedido gera."""
        if acao == "excluir":
            termos = vinculo.gz_tirar_dependente(dados.get("motivo"))
            for outro in self._motor_junto(vinculo, dados):
                termos |= outro.gz_tirar_dependente(dados.get("motivo"))
            return termos
        if acao in ("incluir", "alterar"):
            raise UserError(frases.recusa("incluir_pelo_pedido")["texto"])
        raise UserError(frases.recusa("sem_modulo_termos")["texto"])

    @gz_despacho
    def _gz_motor_termo_gerado(self, termos, acao, dados):
        """Q-C (C2): o termo acabou de nascer para a `acao` com estes `dados` — o dono do termo
        guarda nele o que o efeito vai precisar (a isenção do gestor, com o motivo e quem)."""
        return None

    @gz_despacho
    def _gz_motor_termo_aberto(self, titular):
        """E5: o nome do termo de SAÍDA desta família (o vínculo do titular) ainda esperando a
        assinatura, ou "". O dono do termo de saída responde (o balcão, FR14); aqui, nenhum."""
        return ""

    def _motor_junto(self, vinculo, dados):
        """Os outros dependentes ATIVOS desta família que saem no MESMO termo (`dados["junto"]`:
        ids de vínculo; o FR14 do balcão tira vários num termo só). Fora da família: ignorado."""
        ids = [i for i in (dados.get("junto") or ()) if isinstance(i, int)] \
            if isinstance(dados, dict) else []
        v = vinculo.sudo()
        if not ids:
            return v.browse()
        return v.browse(ids).exists().filtered(
            lambda d: d != v and _dependente_ativo(d) and d.titular_id == v.titular_id
            and d.convenio_id == v.convenio_id)

    @gz_despacho
    def _gz_motor_depois(self, acao, vinculo, ator, dados, resultado):
        """Depois do efeito, na mesma transação (§1.3 passo 7): as pontes só gravam ou
        enfileiram — nada externo (WhatsApp, cobrança) antes do commit."""
        return None

    @staticmethod
    def _motor_linha_vale(acao, v, ator):
        """A ação vale para esta linha (o CATÁLOGO)? E3: o termo de inclusão ASSINADO vale também
        para o titular que ainda aguarda a aprovação (a adesão da família nova, com o termo de
        inclusão à parte): a entrada de todos é na aprovação."""
        if CATALOGO[acao]["linha"](v):
            return True
        return acao == "incluir" and ator.tipo == "termo" \
            and v.tipo_titularidade == "titular" and v.aguardando_aprovacao

    def _motor_etapa(self, acao, ator, dados):
        """Até onde ESTE ator leva agora (§2.0)."""
        if ator.tipo == "publico":
            return "pedido"
        if ator.tipo in ("termo", "sistema"):
            return "efeito"
        if acao == "excluir" and dados.get("falecimento"):
            return "efeito"         # Q62: o dependente falecido sai sem termo
        return "termo" if CATALOGO[acao]["termo"] else "efeito"

    # ══ trava, versão, dia ════════════════════════════════════════════════════════════════════
    def _motor_hoje(self, v):
        """R1: o dia da UNIDADE (a regra única `_gz_hoje_do_vinculo`)."""
        return v.with_env(self.env)._gz_hoje_do_vinculo()

    def _motor_titular_do(self, v):
        """O vínculo do titular da família de `v` (o próprio, se titular; ativo ou o último)."""
        if v.tipo_titularidade == "titular":
            return v
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        return Vinc.search([("paciente_id", "=", v.titular_id.id),
                            ("convenio_id", "=", v.convenio_id.id),
                            ("tipo_titularidade", "=", "titular")],
                           order="ativo desc, id desc", limit=1)

    def _motor_ancoras(self, acao, v, dados):
        """As âncoras da trava: os titulares (res.partner) das famílias tocadas."""
        ancoras = v.titular_id | (v.paciente_id if v.tipo_titularidade == "titular" else v.titular_id)
        novo = self._motor_novo(dados)
        if novo:
            ancoras |= novo.paciente_id if novo.tipo_titularidade == "titular" else novo.titular_id
        return ancoras

    def _motor_travar(self, ancoras, ator):
        """D1 (§1.8, REV-13): a trava das famílias tocadas, sob UM limite de espera
        (`ESPERA_TRAVA_FAMILIA`): a trava consultiva por titular (a mesma `TRAVA_FAMILIA` de
        `_gz_travar_familia`), o toque nas linhas dos titulares (quem chega depois de um commit
        que as gravou recebe a `SerializationFailure` e o Odoo repete com a fotografia nova) e as
        linhas da família, tudo em ordem de id (sem impasse). Família ocupada além do limite → a
        recusa `familia_ocupada` (nada gravado). O termo e o sistema não capturam: o erro sobe ao
        `retrying` do Odoo (ou derruba a rotina, que tenta na próxima rodada)."""
        ids = sorted(set(ancoras.ids))
        if not ids:
            return None
        cr = self.env.cr
        self.env.flush_all()
        try:
            with cr.savepoint(flush=False):
                cr.execute("SET LOCAL lock_timeout = %s", (ESPERA_TRAVA_FAMILIA,))
                for titular_id in ids:
                    cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (TRAVA_FAMILIA, titular_id),
                               log_exceptions=False)
                cr.execute("""SELECT id FROM gz_clinica_paciente_convenio
                               WHERE titular_id = ANY(%s) OR paciente_id = ANY(%s)
                               ORDER BY id FOR NO KEY UPDATE""", (ids, ids), log_exceptions=False)
                cr.execute("""UPDATE gz_clinica_paciente_convenio SET write_date = write_date
                               WHERE paciente_id = ANY(%s) AND tipo_titularidade = 'titular'""",
                           (ids,), log_exceptions=False)
                cr.execute("SET LOCAL lock_timeout = DEFAULT")
        except psycopg2.errors.LockNotAvailable:
            if ator.tipo in ("termo", "sistema"):
                raise
            _logger.info("GZ família (D1): família ocupada (titulares %s), %s.", ids, ator)
            return frases.recusa("familia_ocupada")
        return None

    def _motor_versao(self, acao, v, dados, dia):
        """A versão do contrato que a prévia viu (§1.4): a família e as pessoas (a versão da
        alteração, `_gz_alteracao_versao` — uma fonte), as linhas da família com pendentes, o
        último evento da família, o dia da unidade, a ação e os dados."""
        if acao == "carregar":
            return SEM_PREVIA
        if acao == "alterar":
            # a versão da ALTERAÇÃO (a da família que a prévia da alteração viu, a regra única
            # `_gz_alteracao_versao`): é a que o "Editar contrato" já leva na confirmação
            return v._gz_alteracao_versao()
        titular = self._motor_titular_do(v) or v
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        linhas = (titular | v | Vinc._gz_vinculos_familia(
            titular.paciente_id, titular.convenio_id, incluir_pendentes=True)).sorted("id")
        ultimo = self.env["gz.clinica.vinculo.evento"].sudo().search(
            [("titular_id", "in", (titular.paciente_id | v.titular_id).ids)],
            order="id desc", limit=1).id
        bruto = json.dumps([
            acao, str(dia), titular._gz_alteracao_versao(), ultimo,
            [[x.id, x.ativo, x.aguardando_aprovacao, x.tipo_titularidade, x.titular_id.id,
              x.plano_id.id, str(x.data_inicio_contrato or ""), x.numero_identificacao or "",
              bool(x.paciente_id.falecido)] for x in linhas],
            # o motivo (texto livre) e as confirmações não mudam a regra: ficam fora da versão; E5:
            # nem o que só o canal coleta (`balcao`: o papel, a assinatura eletrônica) nem quem
            # mais sai no mesmo termo (`junto`: a escolha da tela, não o estado da família)
            {k: dados[k] for k in sorted(dados)
             if k not in ("confirmado", "motivo", "balcao", "junto")},
        ], default=str, sort_keys=True)
        return hashlib.sha256(bruto.encode()).hexdigest()[:32]

    # ══ peças comuns da prévia ════════════════════════════════════════════════════════════════
    def _motor_novo(self, dados):
        novo = dados.get("novo_id") if isinstance(dados, dict) else None
        if not isinstance(novo, int):
            return self.env["gz.clinica.paciente.convenio"]
        return self.env["gz.clinica.paciente.convenio"].sudo().browse(novo).exists()

    def _motor_mensalidade(self, titular, delta):
        """{antes, depois, muda} da família de `titular` (vínculo) com `delta` dependentes."""
        antes = titular.gz_mensalidade_da_familia(titular.paciente_id, titular.convenio_id).get(
            "total") or 0.0 if titular else 0.0
        depois = max(antes + (titular.convenio_id.valor_dependente or 0.0) * delta, 0.0) \
            if titular else 0.0
        return {"antes": antes, "depois": depois, "muda": round(antes, 2) != round(depois, 2)}

    def _motor_troca(self, titular, gasta=0):
        """{gasta, usadas, max, restam, periodo_meses}: as trocas da família (a conta de sempre,
        `_gz_trocas_no_periodo`)."""
        plano = titular.plano_id if titular else False
        if not plano:
            return {"gasta": gasta, "usadas": 0, "max": 0, "restam": 0, "periodo_meses": 0}
        do_contrato = titular._gz_depois_do_inicio(titular._gz_inicio_contrato_familia(
            titular.paciente_id.id, titular.convenio_id.id))
        _saidas, usadas = titular._gz_trocas_no_periodo(
            plano, titular.paciente_id, titular.convenio_id, do_contrato, fields.Datetime.now())
        maximo = plano.trocas_max or 0
        return {"gasta": gasta, "usadas": usadas, "max": maximo,
                "restam": max(0, maximo - usadas), "periodo_meses": plano.trocas_periodo_meses}

    def _motor_consultas(self, v, pessoas):
        """S3: as consultas marcadas (daqui em diante, toda a rede) de quem sai."""
        if not pessoas:
            return {"quantas": 0, "proxima": False, "destino": ""}
        quantas, proxima = v._gz_consultas_marcadas(pessoas)
        dia = hoje_da_unidade(self.env, v._gz_empresa_da_regra(),
                              proxima.data_hora) if proxima else False
        return {"quantas": quantas, "proxima": dia, "destino": "particular" if quantas else ""}

    @staticmethod
    def _motor_multa(pessoas, isenta=False, porque=""):
        """O campo `multa` da prévia a partir da multa POR PESSOA (S6: `gz_multa_por_pessoa`;
        S2: `_gz_multa_propria`). O porquê da multa zero sai de `PORQUES_SEM_MULTA`."""
        valor = round(sum(p.get("valor") or 0.0 for p in pessoas), 2)
        if not porque and not valor:
            codigo = next((p for p in pessoas if p.get("porque")), {})
            if codigo:
                porque = frases.PORQUES_SEM_MULTA.get(codigo["porque"], codigo["porque"]) % {
                    "ate": frases.data(codigo.get("ate"))}
        return {"valor": valor, "meses": max([p.get("meses") or 0 for p in pessoas] or [0]),
                "isenta": isenta, "porque": "" if valor else porque, "a_conferir": False,
                "pessoas": [{"vinculo_id": p["vinculo_id"], "nome": p["nome"],
                             "valor": p.get("valor") or 0.0, "meses": p.get("meses") or 0}
                            for p in pessoas]}

    @staticmethod
    def _motor_recusa_saida(v):
        """Q60: a saída barrada (multa ou permanência do próprio vínculo), com o código, ou None.
        A regra e o texto são de `_gz_recusa_saida` (o texto mora em `familia_frases`)."""
        texto = v._gz_recusa_saida()
        return {"codigo": "saida_barrada", "texto": texto} if texto else None

    @staticmethod
    def _motor_pessoa(vinculo, papel, por_que=""):
        return {"id": vinculo.paciente_id.id, "vinculo_id": vinculo.id,
                "nome": vinculo.paciente_id.name or "", "papel": papel, "por_que": por_que}

    # ══ as ações ══════════════════════════════════════════════════════════════════════════════
    # ── excluir (o titular tira o dependente; Q57: com o termo; Q62: o falecido, sem termo) ──
    def _acao_excluir_previa(self, v, ator, dados, dia):
        titular = self._motor_titular_do(v)
        if dados.get("falecimento"):
            return self._excluir_falecido_previa(v, titular, dia)
        junto = self._motor_junto(v, dados)
        saem = v | junto
        if dados.get("isentar") is not None:
            # Q-C (dono, 15/12): a isenção da multa própria na saída é do GESTOR, com motivo
            if not str(dados.get("isentar") or "").strip():
                return {"recusa": frases.recusa("isencao_sem_motivo")}
            if not self._gz_pode_isentar_multa(ator):           # REAUD-5 (C3): um dono só
                return {"recusa": frases.recusa("so_gestor")}
        for pessoa in saem:
            legado = pessoa._gz_previa_saida()
            if legado["erro"]:
                return {"recusa": self._motor_recusa_saida(pessoa) or frases.recusa_da_regra(
                    legado["erro"])}
        if ator.tipo != "termo":
            # E5: o termo de saída da família ainda esperando a assinatura (o dono do termo diz)
            aberto = self._gz_motor_termo_aberto(titular)
            if aberto:
                return {"recusa": frases.recusa("termo_aberto", n=aberto)}
        legado = v._gz_previa_saida()
        plano = titular.plano_id
        # S2/S9: a multa PRÓPRIA do dependente (só quem entrou com a cláusula); a saída não trava.
        # REAUD-1/REAUD-2 (C3): a regra única da multa de quem sai (a mesma do termo e do efeito).
        # A troca no mesmo pedido vem só do termo assinado (a marca que o pedido gravou nele)
        # Decisão 6 (3c): o dia do pedido (`pedido_em`) também só vem do termo, nunca do canal
        multa = self._gz_multa_da_saida(
            saem, dia, dados if ator.tipo in ("termo", "sistema")
            else dict(dados, troca_ids=(), pedido_em=None))
        sem_produto = self._motor_recusa_sem_produto(multa)
        if sem_produto:
            return {"recusa": sem_produto}
        linhas = list(legado["linhas"])
        if junto:
            linhas.insert(1, "Saem no mesmo termo: %s." % ", ".join(
                p.paciente_id.name or "" for p in junto))
        if multa["valor"] or multa["isenta"]:
            # Q-C (C3): a isenção do gestor também se diz ("Sem multa: isenção do gestor.")
            linhas.insert(1, frases.frase_multa(multa))
        return {
            "multa": multa,
            "efetivo_em": "quando %s assinar" % (v.titular_id.name or ""),
            "quem_sai": [self._motor_pessoa(p, "dependente", dados.get("motivo") or "")
                         for p in saem],
            "quem_assina": [{"id": v.titular_id.id, "nome": v.titular_id.name or "",
                             "papel": "titular", "como": "papel"}],
            "termos": [{"evento": "exclusao", "assinante_id": v.titular_id.id,
                        "valem": "quando %s assinar" % (v.titular_id.name or ""),
                        "gerado": False, "termo_id": False}],
            "mensalidade": self._motor_mensalidade(titular, -len(saem)),
            "troca": self._motor_troca(titular),
            "quarentena": {"dias": plano.quarentena_reinclusao_dias or 0,
                           "volta_em": fields.Date.add(dia, days=plano.quarentena_reinclusao_dias)
                           if plano.quarentena_reinclusao_dias else False},
            "consultas": self._motor_consultas(v, saem.paciente_id),
            "desfazer": {"caminho": "Desfazer a saída", "quem": "gestor", "prazo": ""},
            "frases": linhas,
        }

    @api.private
    def _gz_multa_da_saida(self, saem, dia, dados):
        """REAUD-1/REAUD-2 (obra ARQ F3, C3): A MULTA DE QUEM SAI pelo "Tirar do contrato" — o
        campo `multa` da prévia, o valor que o termo de exclusão imprime e o que o efeito cobra:
        cada pessoa pela regra única `_gz_multa_propria_na_saida`, com as exceções que quem chama
        já sabe — a troca no mesmo pedido SÓ para quem sai em par (`dados["troca_ids"]`, os pares
        de `_gz_pares_da_troca` gravados no termo), a isenção do gestor (`dados["isentar"]`,
        Q-C) e o dia do pedido do termo (`dados["pedido_em"]`, decisão 6)."""
        dados = dados if isinstance(dados, dict) else {}
        # Decisão 6 do dono (15/12, 3c): o termo de saída vale a multa do DIA DO PEDIDO (a
        # geração do termo, `dados["pedido_em"]`): o termo, a prévia do efeito e a cobrança dão o
        # mesmo valor, assinado quando for
        dia = saem[:1]._gz_dia_do_pedido_da_saida(dados.get("pedido_em")) or dia
        troca = {i for i in (dados.get("troca_ids") or ()) if isinstance(i, int)}
        isencao = bool(str(dados.get("isentar") or "").strip())
        pessoas, excecoes = [], []
        for pessoa in saem:
            excecao = "troca" if pessoa.id in troca else ("isencao" if isencao else "")
            if excecao and excecao not in excecoes:
                excecoes.append(excecao)
            pessoas.append(pessoa._gz_multa_propria_na_saida(dia, excecao=excecao))
        multa = self._motor_multa(pessoas)
        if excecoes and not multa["valor"]:
            multa["porque"] = frases.PORQUES_SEM_MULTA[excecoes[0]]
            multa["isenta"] = excecoes[0] == "isencao"
        return multa

    def _motor_recusa_sem_produto(self, multa):
        """BUG-7 (C3; decisão do dono de 15/12): a multa de quem sai (> 0) não tem como ser
        cobrada — o plano dela sem o produto da taxa (`_gz_produto_da_taxa`, o mesmo que a fatura
        usa): a prévia RECUSA, em vez de a multa sumir em silêncio. A recusa, ou None."""
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        for pessoa in multa.get("pessoas") or []:
            vinculo = Vinc.browse(pessoa.get("vinculo_id")).exists()
            if pessoa.get("valor") and vinculo and not vinculo._gz_produto_da_taxa():
                return frases.recusa("multa_sem_produto", p=pessoa.get("nome") or "",
                                     v=frases.reais(pessoa["valor"]))
        return None

    def _excluir_falecido_previa(self, v, titular, dia):
        """Q62 (dono): o dependente FALECIDO sai pela recepção, sem termo do titular, com o
        falecimento CONFIRMADO pelo gestor; sem gastar troca e sem quarentena."""
        pessoa = v.paciente_id
        if not (pessoa.falecido or pessoa.data_falecimento):
            return {"recusa": frases.recusa("falecimento_nao_confirmado", p=pessoa.name or "")}
        nome = pessoa.name or ""
        mensalidade = self._motor_mensalidade(titular, -1)
        linhas = ["%s sai do contrato de %s por falecimento (confirmado pelo gestor): sem termo, "
                  "sem multa e sem gastar troca." % (nome, v.titular_id.name or "")]
        if mensalidade["muda"]:
            linhas.append("Mensalidade da família: %s → %s." % (
                frases.reais(mensalidade["antes"]), frases.reais(mensalidade["depois"])))
        return {"efetivo_em": "agora",
                "quem_sai": [self._motor_pessoa(v, "dependente", "falecimento")],
                "multa": {"valor": 0.0, "meses": 0, "isenta": True, "a_conferir": False,
                          "porque": frases.PORQUES_SEM_MULTA["falecimento"], "pessoas": []},
                "mensalidade": mensalidade, "troca": self._motor_troca(titular),
                "frases": linhas}

    def _acao_excluir_efeito(self, vinculo, ator, dados, previa):
        v = vinculo.sudo()
        if dados.get("falecimento"):
            texto = "Saiu do contrato de %s por falecimento (confirmado), pela recepção (%s)." % (
                v.titular_id.name or "", self.env.user.name or "")
            v.with_context(gz_motivo=texto, gz_sem_troca=MARCA,
                           gz_termos_desligados=MARCA).write({"ativo": False})
            return {"vinculo_ids": v.ids}
        if ator.tipo in ("termo", "sistema"):
            # E3: o termo de exclusão ASSINADO pelo titular faz a saída (o caminho de sempre do
            # vínculo: o evento "exclusao", a quarentena e as trocas contam dali), sem um segundo
            # termo de exclusão (este é o termo)
            # S2d (E5): a troca no mesmo termo não cobra a multa própria de quem sai EM PAR
            # (REAUD-2, C3: `troca_ids`, os pares gravados no termo); Q-C: a isenção do gestor
            # (com o motivo no histórico)
            troca = v.id in [i for i in (dados.get("troca_ids") or ()) if isinstance(i, int)]
            contexto = {"gz_troca_no_termo": MARCA} if troca else {}
            motivo = dados.get("motivo") or None
            dia_do_pedido = v._gz_dia_do_pedido_da_saida(dados.get("pedido_em"))
            if dia_do_pedido:
                # decisão 6 (3c): a cobrança é a do dia do pedido — o valor do termo
                contexto.update({MARCA_DIA_DO_PEDIDO: MARCA, "gz_multa_dia": dia_do_pedido})
            if str(dados.get("isentar") or "").strip():
                contexto[MARCA_ISENCAO] = MARCA
                motivo = "%s %s" % (motivo or "", frases.frase_isencao(dados["isentar"]))
            v.with_context(gz_motivo=(motivo or "").strip() or None, gz_termos_desligados=MARCA,
                           **contexto).write({"ativo": False})
            return {"vinculo_ids": v.ids}
        termo = self._gz_motor_gerar_termo("excluir", vinculo, dados)
        if termo:
            self._gz_motor_termo_gerado(termo, "excluir", dados)
        return {"termo_ids": termo.ids if termo else [],
                "vinculo_ids": (v | self._motor_junto(v, dados)).ids,
                "proximo_passo": "Imprima o termo para %s assinar (ou envie o link)."
                % (v.titular_id.name or "")}

    # ── sair pelo próprio (Q49) e virar titular (Q56): o termo é assinado pelo dependente ──
    def _saida_por_si_previa(self, v, ator, dia, acao, acao_texto):
        titular = self._motor_titular_do(v)
        recusa = v._gz_recusa_titular_adulto(v.paciente_id, v._gz_empresa_da_regra(),
                                             acao=acao_texto)
        if recusa:
            return {"recusa": recusa}
        barrada = self._motor_recusa_saida(v)
        if barrada:
            return {"recusa": barrada}
        aberto = self._gz_motor_termo_aberto(titular) if ator.tipo != "termo" else ""
        if aberto:
            return {"recusa": frases.recusa("termo_aberto", n=aberto)}
        nome = v.paciente_id.name or ""
        mensalidade = self._motor_mensalidade(titular, -1)
        return {"efetivo_em": "quando %s assinar" % nome,
                "frases": frases.frases_saida_por_si(acao, nome, v.titular_id.name or "",
                                                     mensalidade),
                "quem_sai": [self._motor_pessoa(v, "dependente", "a pedido próprio")],
                "quem_assina": [{"id": v.paciente_id.id, "nome": nome, "papel": "dependente",
                                 "como": "papel"}],
                "termos": [{"evento": "exclusao", "assinante_id": v.paciente_id.id,
                            "valem": "quando %s assinar" % nome, "gerado": False,
                            "termo_id": False}],
                "multa": {"valor": 0.0, "meses": 0, "isenta": False, "a_conferir": False,
                          "porque": frases.PORQUES_SEM_MULTA["proprio"], "pessoas": []},
                "mensalidade": mensalidade, "troca": self._motor_troca(titular),
                "consultas": self._motor_consultas(v, v.paciente_id),
                "avisos": [{"a_quem": "titular", "como": "nota na ficha (não precisa concordar)"}]}

    def _acao_sair_proprio_previa(self, v, ator, dados, dia):
        return self._saida_por_si_previa(v, ator, dia, "sair_proprio", "assinar a própria saída")

    def _acao_virar_titular_previa(self, v, ator, dados, dia):
        return self._saida_por_si_previa(v, ator, dia, "virar_titular", "ter o próprio contrato")

    def _acao_sair_proprio_efeito(self, vinculo, ator, dados, previa):
        if ator.tipo in ("termo", "sistema"):
            return {"vinculo_ids": vinculo.gz_sair_pelo_proprio(dados.get("motivo")).ids}
        termo = self._gz_motor_gerar_termo("sair_proprio", vinculo, dados)
        return {"termo_ids": termo.ids if termo else []}

    def _acao_virar_titular_efeito(self, vinculo, ator, dados, previa):
        if ator.tipo in ("termo", "sistema"):
            # o termo de saída assinado pelo dependente é ESTE: nenhum termo automático a mais
            return {"vinculo_ids": vinculo.with_context(
                gz_termos_desligados=MARCA).gz_sair_para_ser_titular(dados.get("motivo")).ids}
        termo = self._gz_motor_gerar_termo("virar_titular", vinculo, dados)
        return {"termo_ids": termo.ids if termo else []}

    # ── mudar de titular (Q44/Q53: vale na hora; o termo do novo titular nasce sempre) ──
    def _acao_mudar_titular_previa(self, v, ator, dados, dia):
        novo = self._motor_novo(dados)
        legado = v.gz_mudar_titular_previa(novo)
        if legado["erro"]:
            return {"recusa": self._motor_recusa_saida(v) or frases.recusa_da_regra(
                legado["erro"])}
        mensalidade = self._motor_mensalidade(novo, 1)
        return {"efetivo_em": "agora",
                "quem_sai": [self._motor_pessoa(v, "dependente", "muda de família")],
                "quem_entra": [{"id": v.paciente_id.id, "nome": v.paciente_id.name or "",
                                "papel": "dependente", "na_familia_de": novo.paciente_id.name}],
                "quem_assina": [{"id": novo.paciente_id.id, "nome": novo.paciente_id.name or "",
                                 "papel": "titular", "como": "papel"}],
                "termos": [{"evento": "inclusao", "assinante_id": novo.paciente_id.id,
                            "valem": "agora (o termo é a prova)", "gerado": False,
                            "termo_id": False}],
                "taxa": {"valor": novo.plano_id.taxa_inclusao_dependente or 0.0,
                         "onde": "fatura em rascunho no titular"
                         if novo.plano_id.cobrar_taxas_em == "recepcao" else ""},
                "mensalidade": mensalidade,
                # §1.5 item 6 (C2, ENG-3): a mensalidade da família que recebe a pessoa
                "frases": [legado["texto"]] + ([
                    "Mensalidade da família de %s: %s → %s por mês." % (
                        novo.paciente_id.name or "", frases.reais(mensalidade["antes"]),
                        frases.reais(mensalidade["depois"]))] if mensalidade["muda"] else [])}

    def _acao_mudar_titular_efeito(self, vinculo, ator, dados, previa):
        entra = vinculo.gz_mudar_titular(self._motor_novo(dados).with_env(vinculo.env),
                                         dados.get("motivo"))
        return {"vinculo_ids": (vinculo | entra).ids}

    # ── incluir (a pessoa nova ou a que saiu: linha nova, termo antes, aprovação) ──
    def _acao_incluir_previa(self, v, ator, dados, dia):
        if ator.tipo == "termo":
            return self._incluir_assinado_previa(v, dados)
        pessoas = dados.get("pessoas") if isinstance(dados.get("pessoas"), list) else []
        if not pessoas or not all(isinstance(p, dict) and p.get("nome") for p in pessoas):
            return {"recusa": frases.recusa_da_regra("Confira os dados de quem entra no contrato.")}
        com_cadastro = v._gz_pessoas_com_cadastro(pessoas)
        dicas = v._gz_frases_desfazer_saida(com_cadastro)
        limite = v.gz_previa_entrada(saem=0, entram=len(pessoas), pessoas=com_cadastro)
        if limite["erro"]:
            return {"recusa": frases.recusa_da_regra("\n\n".join(dicas + [limite["erro"]]))}
        plano = v.plano_id
        mensalidade = self._motor_mensalidade(v, len(pessoas))
        nomes = [" ".join(str(p.get("nome") or "").split()) for p in pessoas]
        taxa = (plano.taxa_inclusao_dependente or 0.0) * len(pessoas)
        return {
            "efetivo_em": "quando %s assinar e a recepção aprovar" % (v.paciente_id.name or ""),
            "quem_entra": [{"id": False, "nome": n, "papel": "dependente"} for n in nomes],
            "quem_assina": [{"id": v.paciente_id.id, "nome": v.paciente_id.name or "",
                             "papel": "titular", "como": "papel"}],
            "termos": [{"evento": "inclusao", "assinante_id": v.paciente_id.id,
                        "valem": "quando %s assinar" % (v.paciente_id.name or ""),
                        "gerado": False, "termo_id": False}],
            "taxa": {"valor": taxa, "onde": ("fatura em rascunho no titular"
                                             if plano.cobrar_taxas_em == "recepcao"
                                             else "conta de energia") if taxa else ""},
            "troca": self._motor_troca(v, gasta=limite.get("trocas") or 0),
            "limite": {"max": limite.get("dependentes_max") or 0,
                       "ficariam": limite.get("ficariam") or 0},
            "mensalidade": mensalidade,
            "avisos": [{"a_quem": "associado", "como": d} for d in dicas],
            "frases": dicas + v._gz_alteracao_frases(
                {"incluir": pessoas}, limite, [], nomes, mensalidade["antes"],
                mensalidade["depois"]),
        }

    def _incluir_assinado_previa(self, v, dados):
        """E3: o termo de INCLUSÃO assinado pelo titular. A entrada de quem o termo traz vale na
        APROVAÇÃO da recepção (a conferência do pedido); o termo assinado só confere que ainda vale:
        o titular não ganhou falecimento depois de o termo nascer (BUG-06/C12, a regra única
        `_gz_recusar_inclusao_se_titular_falecido`). `dados["vinculo_ids"]`: quem o termo traz."""
        try:
            v._gz_recusar_inclusao_se_titular_falecido(v.paciente_id)
        except UserError as erro:
            return {"recusa": frases.recusa_da_regra(erro.args[0])}
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        entram = Vinc.browse([i for i in dados.get("vinculo_ids") or () if isinstance(i, int)])
        entram = entram.exists().filtered(lambda d: d.titular_id == v.paciente_id)
        aguardam = entram.filtered("aguardando_aprovacao")
        return {"efetivo_em": "quando a recepção aprovar" if aguardam else "agora",
                "quem_entra": [self._motor_pessoa(d, "dependente") for d in entram],
                "quem_assina": [{"id": v.paciente_id.id, "nome": v.paciente_id.name or "",
                                 "papel": "titular", "como": "assinado"}]}

    def _acao_incluir_efeito(self, vinculo, ator, dados, previa):
        if ator.tipo == "termo":
            # a entrada é na aprovação (`aprovar`); o termo assinado é a prova dela
            return {"vinculo_ids": [p["vinculo_id"] for p in previa["quem_entra"]]}
        if ator.tipo == "sistema":
            Vinc = self.env["gz.clinica.paciente.convenio"].with_context(
                gz_termos_desligados=MARCA).sudo()
            novos = Vinc._gz_incluir_dependentes(
                vinculo.sudo(), list(dados["pessoas"]), origem=dados.get("origem") or "sistema",
                ativo=dados.get("ativo", True))
            return {"vinculo_ids": novos.ids}
        # R1 (E5): a inclusão pedida pela recepção (ou pelo backend) nasce do PEDIDO de inclusão
        # do balcão — o mesmo do "Editar contrato" (o dono do pedido gera o pedido e os termos)
        return self._motor_do_gerado(self._gz_motor_gerar_termo("incluir", vinculo, dados))

    @staticmethod
    def _motor_do_gerado(gerado):
        """O que o gerador do termo devolveu, no resultado: o termo (`gz.contrato`) ou o PEDIDO
        que leva os termos (o "Editar contrato" do balcão) — vazio: nada a assinar."""
        if not gerado:
            return {"termo_ids": []}
        if gerado._name == "gz.contrato":
            return {"termo_ids": gerado.ids}
        return {"pedido_id": gerado.id, "termo_ids": []}

    # ── alterar (o "Editar contrato": dados, UC, quem sai e quem entra num pedido só) ──
    def _acao_alterar_previa(self, v, ator, dados, dia):
        """A prévia da ALTERAÇÃO do núcleo (`_gz_previa_alteracao`, a regra única: limite, trocas,
        quarentena, Q60, quem sai e quem entra) no contrato da prévia. `dados["mudancas"]`: o
        dicionário da alteração (o canal só traduz o formulário dele)."""
        mudancas = dados.get("mudancas") if isinstance(dados.get("mudancas"), dict) else {}
        legado = v._gz_previa_alteracao(mudancas)
        if legado["erro"]:
            return {"recusa": frases.recusa_da_regra(legado["erro"])}
        plano = legado.get("plano") or {}
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        saem = Vinc.browse([int(i) for i in (plano.get("excluir") or {})]).exists()
        entram = plano.get("incluir") or []
        # REAUD-2 (C3): cada entrada isenta UMA saída, a de maior multa (a regra única)
        pares = Vinc._gz_pares_da_troca(saem, len(entram), dia)
        multa = self._gz_multa_da_saida(saem, dia, {"troca_ids": pares.ids})
        sem_produto = self._motor_recusa_sem_produto(multa)
        if sem_produto:
            return {"recusa": sem_produto}
        custo = legado.get("custo") or {}
        limite = legado.get("limite") or {}
        taxa = custo.get("taxa_inclusao") or 0.0
        return {
            "efetivo_em": "quando %s assinar" % (v.paciente_id.name or "")
            if legado.get("precisa_assinar") else "agora",
            "quem_sai": [self._motor_pessoa(d, "dependente", "troca no mesmo termo" if d in pares
                                            else "") for d in saem],
            "quem_entra": [{"id": False, "nome": str(p.get("nome") or ""), "papel": "dependente"}
                           for p in entram],
            "quem_assina": [{"id": v.paciente_id.id, "nome": v.paciente_id.name or "",
                             "papel": "titular", "como": "papel"}]
            if legado.get("precisa_assinar") else [],
            "taxa": {"valor": taxa, "onde": ("fatura em rascunho no titular"
                                             if v.plano_id.cobrar_taxas_em == "recepcao"
                                             else "conta de energia") if taxa else ""},
            "troca": self._motor_troca(v, gasta=limite.get("trocas") or 0),
            "limite": {"max": limite.get("dependentes_max") or 0,
                       "ficariam": limite.get("ficariam") or 0},
            "mensalidade": {"antes": custo.get("mensalidade_antes") or 0.0,
                            "depois": custo.get("mensalidade_depois") or 0.0,
                            "muda": bool(legado.get("mensalidade_muda"))},
            # BUG-3 (C2) e REAUD-2 (C3): a regra única (só quem sai em par não cobra, S2d)
            "multa": multa,
            "avisos": [{"a_quem": "associado", "como": d} for d in legado.get("avisos") or []],
            "frases": list(legado.get("frases") or []),
        }

    def _acao_alterar_efeito(self, vinculo, ator, dados, previa):
        return self._motor_do_gerado(self._gz_motor_gerar_termo("alterar", vinculo, dados))

    # ── cancelar (o pedido; o falecimento do titular, sem multa) ──
    def _acao_cancelar_previa(self, v, ator, dados, dia):
        deps = v._gz_vinculos_familia(v.paciente_id, v.convenio_id).sudo()
        sai = [self._motor_pessoa(v, "titular", dados.get("motivo") or "")] + [
            self._motor_pessoa(d, "dependente", "cai junto com o titular") for d in deps]
        comum = {"quem_sai": sai,
                 "mensalidade": {"antes": self._motor_mensalidade(v, 0)["antes"], "depois": 0.0,
                                 "muda": bool(self._motor_mensalidade(v, 0)["antes"])},
                 "consultas": self._motor_consultas(v, v.paciente_id | deps.paciente_id),
                 "encerra_junto": list(v._gz_abertos_da_familia() or []),
                 "desfazer": {"caminho": "Desfazer cancelamento", "quem": "administrador",
                              "prazo": ""}}
        if dados.get("falecimento"):
            legado = v._gz_previa_obito()
            if legado["erro"]:
                return {"recusa": frases.recusa_da_regra(legado["erro"])}
            return dict(comum, multa={"valor": 0.0, "meses": 0, "isenta": True,
                                      "a_conferir": False, "pessoas": [],
                                      "porque": frases.PORQUES_SEM_MULTA["falecimento"]},
                        frases=list(legado["linhas"]))
        data = dados.get("data") or dia
        isentar = bool(dados.get("isentar"))
        try:
            v.with_env(self.env)._gz_conferir_isencao(data, isentar)
        except AccessError as erro:
            return {"recusa": frases.recusa_da_regra(erro.args[0])}
        legado = v.gz_previa_cancelamento(data, isentar)
        # S6: a multa do cancelamento é a soma por pessoa (a mesma regra do efeito)
        pessoas = [] if isentar else v.gz_multa_por_pessoa(data)
        multa = self._motor_multa(pessoas, isenta=isentar, porque=legado["sem_multa_porque"] or "")
        multa["valor"] = 0.0 if isentar else v.gz_calcular_multa(data)[0]
        linhas = [legado["texto"]]
        if len([p for p in multa["pessoas"] if p["valor"]]) > 1:
            linhas.append(frases.frase_multa(multa))
        return dict(comum, multa=multa, frases=linhas)

    def _acao_cancelar_efeito(self, vinculo, ator, dados, previa):
        motivo = dados.get("motivo") or ""
        if dados.get("falecimento"):
            vinculo.gz_cancelar_por_obito(motivo or None)
        else:
            vinculo.gz_cancelar_contrato(motivo or "Cancelado", dados.get("data"),
                                         bool(dados.get("isentar")))
        return {"vinculo_ids": [p["vinculo_id"] for p in previa["quem_sai"]]}

    # ── transferir (óbito, separação, outro; o gestor) ──
    def _acao_transferir_previa(self, v, ator, dados, dia):
        novo = self._motor_novo(dados)
        antigo_fica = dados.get("antigo_fica") or "sai"
        try:
            v.with_env(self.env)._gz_conferir_transferencia(
                novo, antigo_fica, dados.get("motivo_tipo"), dados.get("motivo"),
                dados.get("prova"), dados.get("termo_novo"))
        except (UserError, AccessError) as erro:
            return {"recusa": frases.recusa_da_regra(erro.args[0])}
        legado = v.gz_transferencia_previa(novo, antigo_fica)
        sai = [self._motor_pessoa(v, "titular", dados.get("motivo_tipo") or "")] \
            if antigo_fica != "dependente" else []
        return {"efetivo_em": "agora", "quem_sai": sai,
                "quem_assina": [{"id": novo.paciente_id.id, "nome": novo.paciente_id.name or "",
                                 "papel": "titular", "como": "papel"}],
                "termos": [{"evento": "adesao", "assinante_id": novo.paciente_id.id,
                            "valem": "assinado antes (anexado)", "gerado": True,
                            "termo_id": False}],
                "troca": self._motor_troca(v),
                "avisos": [{"a_quem": "cooperativa", "como": "tarefa aos gestores"}],
                "frases": list(legado["frases"])}

    def _acao_transferir_efeito(self, vinculo, ator, dados, previa):
        novo = self._motor_novo(dados).with_env(vinculo.env)
        vinculo.gz_transferir_titularidade(
            novo, dados.get("antigo_fica") or "sai", motivo=dados.get("motivo"),
            motivo_tipo=dados.get("motivo_tipo"), prova=dados.get("prova"),
            prova_nome=dados.get("prova_nome"), termo_novo=dados.get("termo_novo"),
            termo_novo_nome=dados.get("termo_novo_nome"))
        return {"vinculo_ids": (vinculo | novo).ids}

    # ── desfazer a saída (Q50; o gestor) ──
    def _acao_desfazer_saida_previa(self, v, ator, dados, dia):
        saida, recusa = v._gz_desfazer_conferir()
        if recusa:
            return {"recusa": frases.recusa_da_regra(recusa)}
        titular = self._motor_titular_do(v)
        return {"efetivo_em": "agora",
                "quem_entra": [self._motor_pessoa(v, "dependente", "a saída foi engano")],
                "mensalidade": self._motor_mensalidade(titular, 1),
                "troca": self._motor_troca(titular),
                "frases": ["%s volta ao contrato de %s como se não tivesse saído: sem taxa, sem "
                           "gastar troca e sem recomeçar o prazo de uso do desconto. A saída e o "
                           "desfazer ficam no histórico." % (v.paciente_id.name or "",
                                                             v.titular_id.name or "")]}

    def _acao_desfazer_saida_efeito(self, vinculo, ator, dados, previa):
        vinculo.gz_desfazer_saida(dados.get("motivo"))
        return {"vinculo_ids": vinculo.ids}

    # ── desfazer o cancelamento (D6; só o administrador do sistema) ──
    def _acao_desfazer_cancelamento_previa(self, v, ator, dados, dia):
        legado = v.with_env(self.env).gz_previa_desfazer_cancelamento()
        if legado["erro"]:
            return {"recusa": frases.recusa_da_regra(legado["erro"])}
        return {"efetivo_em": "agora", "frases": list(legado["linhas"])}

    def _acao_desfazer_cancelamento_efeito(self, vinculo, ator, dados, previa):
        vinculo.gz_desfazer_cancelamento(dados.get("motivo"))
        return {"vinculo_ids": vinculo.ids}

    # ── carregar (o sistema: migração, fábrica de testes) ──
    def _acao_carregar_previa(self, v, ator, dados, dia):
        return {"efetivo_em": "agora"}

    def _acao_carregar_efeito(self, vinculo, ator, dados, previa):
        criado = self.env["gz.clinica.paciente.convenio"].create(dict(dados))
        return {"vinculo_ids": criado.ids}
