# -*- coding: utf-8 -*-
"""Onda 3, Tempo 1 (O3C, 25/11/2026): a FOTOGRAFIA do "Editar contrato".

O balcão vai passar a perguntar ao núcleo (`gz.clinica.paciente.convenio._gz_previa_alteracao`)
o que a revisão mostra hoje (PLANO_O3 §3). Antes de trocar, a fotografia congela a resposta de
HOJE (`_gz_previa`) para cerca de 40 formulários sobre uma família com CPF e trocas configuradas —
e o caminho novo (`_gz_previa_via_nucleo`) tem de dar EXATAMENTE o mesmo:

    _gz_previa (antigo) == _gz_previa_via_nucleo == tests/data/o3_fotografia.json

No T1 os três foram comparados (44/44). No T2 o antigo saiu: `_gz_previa` É o caminho do núcleo,
e a comparação é com o JSON.

T3 — 3a (O3T3A, 25/11/2026, D2 ligado): o JSON foi refeito SÓ nos casos que mudam de propósito —
o endereço, o sexo e a grafia do nome mudam sem termo (a chave `sem_termo` aparece, o aditivo
perde a linha): `so_numero_da_casa`, `endereco_bairro_e_complemento`, `so_sexo_do_titular`,
`sem_email_com_motivo`, `misto_tudo_junto`; e ganhou três casos novos (`grafia_do_nome_do_titular`,
`grafia_do_nome_da_lia`, `lia_nome_abreviado`). Cada um tem o seu teste em `test_o3t3a_d2.py`; os
outros casos continuam iguais.

O JSON foi gerado uma vez a partir do antigo (`GZ_O3_FOTOGRAFIA_GRAVAR=1`) e conferido à mão. As
datas que dependem do dia de hoje (o fim da quarentena, o da permanência) aparecem no JSON como
`<data>` (só no texto da recusa); antigo × núcleo compara sem normalizar nada.

Cada caso roda num savepoint desfeito no fim (o próximo parte da mesma família).

Rodar: --test-tags gz_o3t2 (ou gz_o3c)
"""
import json
import logging
import os
import re
from datetime import timedelta

from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf

from odoo.addons.gz_portal_recepcao.models.editar import CAMPOS_TITULAR_FORM
from .comum_r3 import CPF
from .comum_r4 import UC_NOVA, _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

_logger = logging.getLogger(__name__)

ARQUIVO = os.path.join(os.path.dirname(__file__), "data", "o3_fotografia.json")
GRAVAR = os.environ.get("GZ_O3_FOTOGRAFIA_GRAVAR") == "1"
PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"
DATA = re.compile(r"\b\d{2}/\d{2}/\d{4}\b")

UC_OUTRA_FAMILIA = "555666777"
UC_OUTRO_CONVENIO = "444555666"
CPF_LIA = _cpf("733700011")
CPF_OUTRO_CADASTRO = _cpf("733700012")
CPF_QUARENTENA = _cpf("733700013")
CPF_ADULTO_NOVO = _cpf("733700014")

THEO = {"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02", "parentesco": "filho",
        "cpf": "", "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
ANA = {"nome": "Ana Clara Pereira", "data_nascimento": "1995-07-07", "parentesco": "outro",
       "cpf": CPF_ADULTO_NOVO, "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
RUI = {"nome": "Rui Saiu Pereira", "data_nascimento": "1990-03-03", "parentesco": "outro",
       "cpf": CPF_QUARENTENA, "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}

#: nome → {"titular": {campo: valor}, "deps": {"Lia"|"Davi": {campo: valor}}, "novos": [...],
#: "motivo": texto do "sem e-mail", "preparar": método da classe}
CASOS = {
    # ── nada / titular ──────────────────────────────────────────────
    "nada_mudou": {},
    "email_do_formulario_e_ignorado": {"titular": {"email": "outro.email@example.com"}},
    "so_numero_da_casa": {"titular": {"numero": "999"}},
    "endereco_bairro_e_complemento": {"titular": {"bairro": "Vila Nova", "complemento": "Casa 2"}},
    "so_nome_do_titular": {"titular": {"nome": "Carlos Pereira Dias Souza"}},
    # O3T3A (D2): a grafia do nome (só maiúsculas e acento) muda sem termo; abreviar assina
    "grafia_do_nome_do_titular": {"titular": {"nome": "CARLOS PEREIRA DÍAS"}},
    "so_nascimento_do_titular": {"titular": {"nascimento": "1985-04-13"}},
    "so_sexo_do_titular": {"titular": {"sexo": "F"}},
    "nome_e_nascimento_do_titular": {"titular": {"nome": "Carlos Pereira Dias Souza",
                                                 "nascimento": "1985-04-13"}},
    "titular_invalido_nascimento_futuro": {"titular": {"nascimento": "2999-01-01"}},
    "sem_email_sem_motivo": {"titular": {"numero": "121"}, "preparar": "_sem_email"},
    "sem_email_com_motivo": {"titular": {"numero": "121"}, "motivo": "Não usa e-mail",
                             "preparar": "_sem_email"},
    # ── dependentes: correção × troca, CPF ──────────────────────────
    "lia_so_nome": {"deps": {"Lia": {"nome": "Lia Pereira Dias Souza"}}},
    "grafia_do_nome_da_lia": {"deps": {"Lia": {"nome": "LIA PEREIRA DIAS"}}},
    "lia_nome_abreviado": {"deps": {"Lia": {"nome": "Lia P. Dias"}}},
    "lia_nome_e_nascimento_outra_pessoa": {"deps": {"Lia": {"nome": "Joana Outra Pessoa",
                                                            "data_nascimento": "2012-01-01"}}},
    "lia_cpf_vazio_para_completo_e_nome": {"deps": {"Lia": {"cpf": CPF_LIA,
                                                            "nome": "Lia Pereira Dias Souza"}}},
    "lia_cpf_do_titular_e_nome": {"deps": {"Lia": {"cpf": CPF, "nome": "Lia Dias Souza"}}},
    "lia_filiacao": {"deps": {"Lia": {"nome_mae": "Rosa Maria Pereira Dias"}}},
    "davi_cpf_completo_e_nome_outra_pessoa": {"deps": {"Davi": {
        "cpf": CPF_OUTRO_CADASTRO, "nome": "Davi Pereira Dias Souza"}}},
    "davi_so_cpf": {"deps": {"Davi": {"cpf": CPF_OUTRO_CADASTRO}}},
    "davi_cpf_do_titular": {"deps": {"Davi": {"cpf": CPF}}},
    "davi_cpf_de_outro_cadastro": {"deps": {"Davi": {"cpf": CPF_OUTRO_CADASTRO}},
                                   "preparar": "_outro_cadastro"},
    "davi_nascimento_invalido": {"deps": {"Davi": {"data_nascimento": "2999-01-01"}}},
    "dois_erros_em_dois_dependentes": {"deps": {
        "Lia": {"nome": "Joana Outra Pessoa", "data_nascimento": "2012-01-01"},
        "Davi": {"cpf": CPF}}},
    # ── UC ──────────────────────────────────────────────────────────
    "uc_igual_em_outro_formato": {"titular": {"uc": "123.456.789"}},
    "uc_nova": {"titular": {"uc": UC_NOVA}},
    "uc_de_outra_familia_no_mesmo_convenio": {"titular": {"uc": UC_OUTRA_FAMILIA},
                                              "preparar": "_outra_familia"},
    "uc_de_outro_convenio": {"titular": {"uc": UC_OUTRO_CONVENIO},
                             "preparar": "_outro_convenio"},
    "uc_fora_do_formato": {"titular": {"uc": "12-ab"}},
    # ── exclusão ────────────────────────────────────────────────────
    "exclusao_da_lia": {"deps": {"Lia": {"sai": "pedido_titular"}}},
    "exclusao_da_lia_em_papel": {"deps": {"Lia": {"sai": "mudou"}},
                                 "preparar": "_eletronica_desligada"},
    "exclusao_com_bloqueio": {"deps": {"Lia": {"sai": "outro"}}, "preparar": "_permanencia_lia"},
    "exclusao_sem_bloqueio_do_outro": {"deps": {"Davi": {"sai": "outro"}},
                                       "preparar": "_permanencia_lia"},
    "motivo_forjado": {"deps": {"Lia": {"sai": "obito"}}},
    # ── inclusão, troca, limite ─────────────────────────────────────
    "inclusao_de_um": {"novos": [THEO]},
    "inclusao_de_dois": {"novos": [THEO, ANA]},
    "inclusao_com_cpf_do_titular": {"novos": [dict(ANA, cpf=CPF)]},
    "troca_dentro_do_limite": {"deps": {"Lia": {"sai": "pedido_titular"}}, "novos": [THEO]},
    "troca_com_trocas_esgotadas": {"deps": {"Lia": {"sai": "pedido_titular"}}, "novos": [THEO],
                                   "preparar": "_trocas_esgotadas"},
    "limite_do_plano": {"novos": [THEO], "preparar": "_limite_dois"},
    "titular_falecido_e_inclusao": {"novos": [THEO], "preparar": "_titular_falecido"},
    "titular_falecido_e_exclusao": {"deps": {"Lia": {"sai": "pedido_titular"}},
                                    "preparar": "_titular_falecido"},
    "quarentena_c13": {"novos": [RUI], "preparar": "_quarentena_60"},
    "quarentena_zero_nao_espera": {"novos": [RUI], "preparar": "_quarentena_0"},
    # ── misto e mensalidade ─────────────────────────────────────────
    "misto_tudo_junto": {"titular": {"numero": "999", "uc": UC_NOVA},
                         "deps": {"Lia": {"nome": "Lia Pereira Dias Souza"},
                                  "Davi": {"sai": "mudou"}},
                         "novos": [THEO]},
    "mensalidade_sai_um_entram_dois": {"deps": {"Davi": {"sai": "pedido_titular"}},
                                       "novos": [THEO, ANA]},
}


def _normalizar(previa):
    """A prévia como fica no JSON: a data do dia (fim da quarentena/permanência) vira `<data>`; a
    `versao_familia` (T2: um hash do cadastro, muda a cada execução) não entra."""
    saida = json.loads(json.dumps(previa, sort_keys=True, default=str))
    saida.pop("versao_familia", None)
    if isinstance(saida.get("erro"), str):
        saida["erro"] = DATA.sub("<data>", saida["erro"])
    # correção 1 da obra 0512 (REV-2/Q50): a frase do "Desfazer a saída" traz a data da saída
    if isinstance(saida.get("desfazer_saida"), list):
        saida["desfazer_saida"] = [DATA.sub("<data>", frase) for frase in saida["desfazer_saida"]]
    return saida


class _Fotografia(_R4):

    def setUp(self):
        super().setUp()
        self.vinculo = self._contrato_aprovado().titular_vinculo_id
        self.plano = self.vinculo.plano_id.sudo()
        # a família "com trocas configuradas"; a quarentena no padrão de hoje (0, dono 24/11)
        self._plano({"dependentes_max": 5, "trocas_max": 1, "trocas_periodo_meses": 12,
                     "quarentena_reinclusao_dias": 0})
        familia = self._familia(self.vinculo)
        self.deps = {nome.split()[0]: familia.filtered(lambda v, n=nome: v.paciente_id.name == n)
                     for nome in ("Lia Pereira Dias", "Davi Pereira Dias")}
        self.assertTrue(all(self.deps.values()), "cenário: Lia e Davi na família")
        self.assertFalse(self.deps["Lia"].paciente_id.vat, "cenário: Lia sem CPF")
        self.assertTrue(self.deps["Davi"].paciente_id.vat, "cenário: Davi com CPF")

    # ── preparos ───────────────────────────────────────────────────────
    def _plano(self, valores):
        self.plano.with_context(gz_plano_sem_versao=marca_do_servidor()).write(valores)

    def _sem_email(self):
        # o cadastro antigo sem e-mail (a troca de contato é do "Atualizar contato": a marca do
        # servidor monta o cenário pelo caminho do sistema)
        self.vinculo.paciente_id.sudo().with_context(
            gz_contato_troca=marca_do_servidor()).write({"email": False})

    def _outro_cadastro(self):
        self.env["res.partner"].sudo().create({"name": "Outra Pessoa Qualquer",
                                               "is_paciente": True,
                                               "data_nascimento": NASCIMENTO_ADULTO, "vat": CPF_OUTRO_CADASTRO})

    def _titular_em(self, convenio, uc, base):
        pessoa = self.env["res.partner"].sudo().create({
            "name": "Vizinho %s" % base, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf(base),
            "phone": "48999%s" % base[-6:]})
        self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": pessoa.id, "convenio_id": convenio.id, "numero_identificacao": uc})

    def _outra_familia(self):
        self._titular_em(self.vinculo.convenio_id, UC_OUTRA_FAMILIA, "733700021")

    def _outro_convenio(self):
        convenio = self.env["res.partner"].sudo().create({
            "name": "Outra Cooperativa (o3c)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 30.0, "valor_dependente": 15.0})
        self.env["gz.clinica.plano.comercial"].sudo().create({
            "name": "Plano Outra (o3c)", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01"})
        self._titular_em(convenio, UC_OUTRO_CONVENIO, "733700022")

    def _eletronica_desligada(self):
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_ELETRONICA, "False")

    def _permanencia_lia(self):
        self._plano({"permanencia_meses": 12})
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_inicio_contrato = "
                            "CURRENT_DATE WHERE id = %s", (self.deps["Lia"].id,))
        self.env.invalidate_all()

    def _trocas_esgotadas(self):
        self._plano({"trocas_max": 0})

    def _limite_dois(self):
        self._plano({"dependentes_max": 2})

    def _titular_falecido(self):
        self.vinculo.paciente_id.sudo()._gz_registrar_falecimento(
            self.unidade._gz_hoje() - timedelta(days=1), self.gestor, self.unidade)

    def _ex_dependente_rui(self):
        pessoa = self.env["res.partner"].sudo().create({
            "name": RUI["nome"], "is_paciente": True, "vat": CPF_QUARENTENA,
            "data_nascimento": RUI["data_nascimento"], "gz_nome_mae": RUI["nome_mae"],
            "gz_nome_pai": RUI["nome_pai"]})
        dep = self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": pessoa.id, "convenio_id": self.vinculo.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": self.vinculo.paciente_id.id,
            "numero_identificacao": self.vinculo.numero_identificacao})
        dep.write({"ativo": False})

    def _quarentena_60(self):
        # C13 (onda 2): com a quarentena configurada (> 0) a prévia recusa quem acabou de sair
        self._plano({"quarentena_reinclusao_dias": 60, "trocas_max": 5})
        self._ex_dependente_rui()

    def _quarentena_0(self):
        self._plano({"quarentena_reinclusao_dias": 0, "trocas_max": 5})
        self._ex_dependente_rui()

    # ── o formulário como o controlador monta ─────────────────────────
    def _ambiente(self):
        return self.env["gz.recepcao.porta"].with_user(self.recep)._gz_ambiente(self.unidade)

    def _entrada(self, env, caso):
        Editar = env["gz.recepcao.editar"]
        vinculo = env["gz.clinica.paciente.convenio"].browse(self.vinculo.id)
        form = Editar._gz_form(vinculo)
        campos = tuple(c for c in CAMPOS_TITULAR_FORM + ("uc",) if c != "email")
        titular = {c: str(form["titular"].get(c) or "") for c in campos}
        titular.update(caso.get("titular") or {})
        por_vid = {self.deps[nome].id: mudar for nome, mudar in (caso.get("deps") or {}).items()}
        existentes = []
        for dep in form["dependentes"]:
            item = {"vid": str(dep["vid"])}
            item.update({c: str(dep.get(c) or "") for c in
                         ("nome", "data_nascimento", "cpf", "nome_mae", "nome_pai", "sai")})
            item.update(por_vid.get(dep["vid"], {}))
            existentes.append(item)
        novos = [dict(n) for n in caso.get("novos") or []]
        unidade = env["res.company"].browse(self.unidade.id)
        return (vinculo, unidade, titular, existentes, novos, caso.get("motivo") or None)

    def _rodar(self, nome, caso, caminhos):
        """{caminho: prévia} do caso, num savepoint desfeito no fim."""
        resultado = {}

        class _Desfazer(Exception):
            pass

        try:
            with self.env.cr.savepoint():
                if caso.get("preparar"):
                    getattr(self, caso["preparar"])()
                self.env.flush_all()
                for caminho in caminhos:
                    env = self._ambiente()
                    env.invalidate_all()
                    resultado[caminho] = getattr(env["gz.recepcao.editar"], caminho)(
                        *self._entrada(env, caso))
                    env.flush_all()
                raise _Desfazer()
        except _Desfazer:
            pass
        # o savepoint desfaz o banco, não os caches do registro (o `get_param` da assinatura
        # eletrônica ficava "False" para os casos seguintes)
        self.env.invalidate_all()
        self.env.registry.clear_cache()
        self.env.cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s",
                            (PARAMETRO_ELETRONICA,))
        no_banco = self.env.cr.fetchone()
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param(PARAMETRO_ELETRONICA, "False")
        ICP.set_param(PARAMETRO_ELETRONICA, "True")
        self.assertTrue(self.env["gz.recepcao.saida"]._gz_eletronica(),
                        "o caso %s foi desfeito (no banco: %s)" % (nome, no_banco))
        return resultado

    def _fotografia(self):
        with open(ARQUIVO, encoding="utf-8") as arquivo:
            return json.load(arquivo)


@tagged("post_install", "-at_install", "gz_o3c", "gz_o3t2", "gz_o3t3a", "gz_portal_recepcao")
class TestO3Fotografia(_Fotografia, HttpCase):
    """Onda 3, T2: a tela passou a perguntar ao núcleo (`_gz_previa` → `_gz_previa_via_nucleo`); o
    caminho antigo não existe mais. A prévia da tela == o JSON (gerado no T1 do código antigo).
    Mudança de propósito (correção 1 da obra 0512, REV-2/Q50): nos casos `quarentena_c13` e
    `quarentena_zero_nao_espera` (o Rui volta à família de onde saiu) entra a frase do "Desfazer a
    saída" — antes da recusa, e na chave `desfazer_saida` quando não há recusa."""

    def test_previa_igual_a_fotografia(self):
        obtido = {nome: _normalizar(self._rodar(nome, caso, ("_gz_previa",))["_gz_previa"])
                  for nome, caso in CASOS.items()}
        if GRAVAR:
            os.makedirs(os.path.dirname(ARQUIVO), exist_ok=True)
            with open(ARQUIVO, "w", encoding="utf-8") as arquivo:
                json.dump(obtido, arquivo, ensure_ascii=False, indent=1, sort_keys=True)
                arquivo.write("\n")
            _logger.warning("fotografia O3 GRAVADA em %s (%d casos): confira à mão", ARQUIVO,
                            len(obtido))
        fotografia = self._fotografia()
        self.assertEqual(sorted(fotografia), sorted(CASOS), "os casos do JSON são os da lista")
        batem = [nome for nome in CASOS if obtido[nome] == fotografia[nome]]
        _logger.info("fotografia O3 (T2): %d/%d casos batem; divergem: %s", len(batem),
                     len(CASOS), ", ".join(n for n in CASOS if n not in batem) or "nenhum")
        for nome in CASOS:
            with self.subTest(caso=nome):
                self.assertEqual(obtido[nome], fotografia[nome])

    def test_casos_cobrem_o_que_o_plano_pede(self):
        """A fotografia tem de ter recusa e aceite: se todos os casos dessem erro (ou nenhum), a
        comparação provaria pouco."""
        fotografia = self._fotografia()
        com_erro = [n for n, p in fotografia.items() if p["erro"]]
        sem_erro = [n for n, p in fotografia.items() if not p["erro"]]
        self.assertGreaterEqual(len(CASOS), 30)
        self.assertGreaterEqual(len(com_erro), 12, com_erro)
        self.assertGreaterEqual(len(sem_erro), 12, sem_erro)
        self.assertTrue(any(p.get("uc") for p in fotografia.values()), "um caso troca a UC")
        self.assertTrue(any(p.get("trocas") for p in fotografia.values()), "um caso é troca")
        self.assertTrue(any(p.get("papel_obrigatorio") for p in fotografia.values()))
        self.assertTrue(any(p.get("mensalidade_muda") for p in fotografia.values()))
