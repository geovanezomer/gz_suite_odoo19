# -*- coding: utf-8 -*-
"""FN1 (21/10/2026, pacote 2110b): os ajustes do dono no funil curto — `decisao_n.md`.

1. o e-mail do titular é OBRIGATÓRIO no site (T3 e a correção dos dados do pedido), conferido no
   servidor; o pedido antigo sem e-mail não trava a aprovação (só o envio pelo site exige);
2. o CPF do dependente é OBRIGATÓRIO no site (cadastro, inclusão e alteração), conferido no
   servidor: dígitos, diferente do titular, sem repetir no pedido; o dependente antigo sem CPF
   passa a pedir o CPF quando a alteração é enviada; fora do site (`_gz_validar` sem a chave),
   continua opcional; FP1/F7 (19.0.5.19.0): obrigatório a partir de 18 anos — estes testes usam
   o dependente ADULTO para a recusa (o menor sem CPF passa: `test_p1_cpf_idade.py`);
3. a tela das fotos (T6) traz o ALERTA dos documentos — e o "Ainda falta" da tela final, o mesmo;
4. sem "Prefiro fazer com ajuda" depois de assinado (os tours `gz_adesao_fluxo_curto`);
5. "Faltam só 2 fotos" / "Falta só 1 foto"; nada de "Convênio Convênio" (os tours).

O WhatsApp é SEMPRE simulado; os termos são reais (como na FM2)."""
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged

from .test_adesao import _Base
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR, _foto
from .test_m2_funil_curto import DEP, _M2

CPF_LIA = "915.851.260-80"
CPF_TEO = "797.859.998-15"
TEO = dict(DEP, nome="Téo Pereira Dias", data_nascimento="2019-02-02", cpf=CPF_TEO)
#: FP1/F7 (22/10/2026): o CPF do dependente é obrigatório a partir de 18 anos
ADULTO = "1990-03-03"
ALERTA = ("Atenção: a liberação do seu cadastro para agendar consultas e exames depende do "
          "recebimento destes documentos. Envie agora, depois pelo link que chega no seu "
          "WhatsApp, ou leve à recepção da %s.")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn1")
class TestN1Validar(TransactionCase, _Base):
    """A regra do dependente: o site pede o CPF; fora do site, segue opcional."""

    def test_cpf_obrigatorio_so_com_a_chave_do_site(self):
        Linha = self.env["gz.clinica.adesao.dependente"]
        sem_cpf = dict(DEP, cpf="")
        vals, erro = Linha._gz_validar(sem_cpf, filiacao_obrigatoria=True)
        self.assertFalse(erro, "fora do site o CPF continua opcional")
        self.assertFalse(vals["cpf"])
        vals, erro = Linha._gz_validar(sem_cpf, filiacao_obrigatoria=True, exigir_cpf=True)
        self.assertIsNone(vals)
        self.assertEqual(erro, "Informe o CPF de Lia Pereira Dias.")
        _vals, erro = Linha._gz_validar(dict(DEP, cpf="123.456.789-00"), filiacao_obrigatoria=True,
                                        exigir_cpf=True)
        self.assertRegex(erro, r"^CPF inválido para Lia Pereira Dias")
        # o que não é texto (número, lista) não derruba a página: é "Informe o CPF"
        _vals, erro = Linha._gz_validar(dict(DEP, cpf=91585126080), filiacao_obrigatoria=True,
                                        exigir_cpf=True)
        self.assertEqual(erro, "Informe o CPF de Lia Pereira Dias.")
        vals, erro = Linha._gz_validar(dict(DEP, cpf=CPF_LIA), filiacao_obrigatoria=True,
                                       exigir_cpf=True)
        self.assertFalse(erro)
        self.assertEqual(vals["cpf"], "91585126080")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn1")
class TestN1Site(_M2, HttpCase):

    def _ate_os_dependentes(self):
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])

    # ── 1. o e-mail ─────────────────────────────────────────────────────
    def test_t3_sem_email_ou_com_email_errado_o_servidor_recusa(self):
        self._ate_o_formulario()
        # FW2: o e-mail vem da tela 2 (celular e e-mail); aqui, o pedido sem ele (como os de antes)
        # — o servidor continua recusando os dados do titular sem e-mail
        email_da_tela2 = self._adesao().t_email
        self.assertEqual(email_da_tela2, "titular.fw2@example.com")
        self._adesao().sudo().t_email = False
        casos = [
            ("", "Informe o seu e-mail (ex.: nome@gmail.com)."),
            ("   ", "Informe o seu e-mail (ex.: nome@gmail.com)."),
            ("carlos", "Confira o e-mail"),
            ("carlos@", "Confira o e-mail"),
            ("carlos@example", "Confira o e-mail"),
            ("carlos@example.c", "Confira o e-mail"),
            ("carlos @example.com", "Confira o e-mail"),
            ("carlos@example.com,ana@example.com", "Confira o e-mail"),
        ]
        for email, erro in casos:
            with self.subTest(email=email):
                r = self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, email=email),
                              documentos_depois=True)
                self.assertFalse(r["ok"], r)
                self.assertIn(erro, r["erro"])
        # sem a chave "email" (página antiga): também
        dados = dict(DADOS_TITULAR)
        dados.pop("email")
        r = self._rpc("/adesao/api/titular", dados=dados, documentos_depois=True)
        self.assertFalse(r["ok"])
        self.assertFalse(self._adesao().t_nome, "nada gravado com o e-mail recusado")
        r = self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, email=" carlos@example.com "),
                      documentos_depois=True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self._adesao().t_email, "carlos@example.com")
        # FW2: sem o e-mail nos dados, vale o da tela 2 (obrigatório lá)
        r = self._rpc("/adesao/api/titular", dados=dados, documentos_depois=True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self._adesao().t_email, "carlos@example.com")

    def test_correcao_dos_dados_pelo_site_exige_email_mas_o_pedido_antigo_nao_trava(self):
        """A correção dos dados do titular (alteração do pedido) exige o e-mail; o pedido antigo
        sem e-mail que só mexe nos dependentes, não — e a aprovação no balcão também não."""
        _r, adesao = self._ate_revisar()
        adesao.sudo().t_email = False                         # o pedido de antes da 2110b
        dep = adesao.dependente_ids
        lia = dict(DEP, cpf=CPF_LIA, id=dep.id)
        with self.assertRaisesRegex(UserError, r"Informe o seu e-mail"):
            adesao._gz_salvar_edicao([lia], titular=dict(DADOS_TITULAR, email="", numero="121"),
                                     aceite=True)
        with self.assertRaisesRegex(UserError, r"Confira o e-mail"):
            adesao._gz_salvar_edicao([lia], titular=dict(DADOS_TITULAR, email="carlos@x",
                                                         numero="121"), aceite=True)
        adesao.invalidate_recordset()
        self.assertEqual(adesao.t_numero, "120", "nada mudou")
        # só os dependentes: segue sem e-mail
        r = adesao._gz_salvar_edicao([lia, dict(TEO)], aceite=True)
        self.assertTrue(r["mudou"])
        self.assertFalse(adesao.t_email)
        # a aprovação (balcão) não pede e-mail: assina, as fotos chegam e aprova
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={
            "tipo_documento": "cnh", "foto_documento": _foto((20, 30, 200))})["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={}, concluir=True)["ok"])
        adesao.invalidate_recordset()
        adesao.action_aprovar()
        self.assertEqual(adesao.estado, "concluida")

    # ── 2. o CPF do dependente ──────────────────────────────────────────
    def test_cadastro_dependente_sem_cpf_invalido_do_titular_ou_repetido_e_recusado(self):
        self._ate_os_dependentes()
        casos = [
            # FP1/F7: o CPF é obrigatório a partir de 18 anos (o menor sem CPF passa: test_p1_cpf_idade)
            ([dict(DEP, cpf="", data_nascimento=ADULTO)], "Informe o CPF de Lia Pereira Dias: a partir de 18 anos, o CPF é obrigatório."),
            ([dict(DEP, cpf="111.111.111-11")], "CPF inválido para Lia Pereira Dias"),
            ([dict(DEP, cpf="915.851.260-81")], "CPF inválido para Lia Pereira Dias"),
            ([dict(DEP, cpf=CPF_NOVO)], "O CPF de Lia Pereira Dias é o mesmo do titular."),
            ([dict(DEP, cpf=CPF_LIA), dict(TEO, cpf="91585126080")],
             "O mesmo CPF aparece em dois dependentes (Lia Pereira Dias e Téo Pereira Dias)."),
        ]
        for dependentes, erro in casos:
            with self.subTest(erro=erro):
                r = self._rpc("/adesao/api/enviar", dependentes=dependentes, revisar=True)
                self.assertFalse(r["ok"], r)
                self.assertIn(erro, r["erro"])
        adesao = self._adesao()
        self.assertEqual(adesao.estado, "identificada", "nada foi enviado")
        self.assertFalse(adesao.dependente_ids)
        r = self._rpc("/adesao/api/enviar", dependentes=[dict(DEP, cpf=CPF_LIA), TEO], revisar=True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(sorted(adesao.dependente_ids.mapped("cpf")), ["79785999815", "91585126080"])

    def test_so_eu_continua_sem_cpf_nenhum(self):
        self._ate_os_dependentes()
        r = self._rpc("/adesao/api/enviar", dependentes=[], revisar=True)
        self.assertTrue(r["ok"], r)

    def test_inclusao_exige_o_cpf_do_dependente_e_nao_pede_email(self):
        r = self._rpc("/adesao/api/identificar", cpf=self.titular.vat, convenio_id=self.coop.id)
        self.assertTrue(r["ok"] and r["encontrado"], r)
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"] and not info.get("cadastro"), info)
        # FP1/F7: obrigatório a partir de 18 anos
        r = self._rpc("/adesao/api/enviar", dependentes=[dict(DEP, cpf="", data_nascimento=ADULTO)],
                      revisar=True)
        self.assertFalse(r["ok"])
        self.assertIn("Informe o CPF de Lia Pereira Dias: a partir de 18 anos, o CPF é obrigatório.", r["erro"])
        r = self._rpc("/adesao/api/enviar", dependentes=[dict(DEP, cpf=self.titular.vat)],
                      revisar=True)
        self.assertFalse(r["ok"])
        self.assertIn("é o mesmo do titular", r["erro"])
        # sem T3: o e-mail do titular não entra (o cadastro dele é o do balcão)
        r = self._rpc("/adesao/api/enviar", dependentes=[dict(DEP, cpf=CPF_LIA)], revisar=True)
        self.assertTrue(r["ok"], r)

    def test_alteracao_pede_o_cpf_do_dependente_antigo(self):
        """O dependente gravado num pedido antigo sem CPF: a alteração enviada pelo site passa a
        pedir o CPF dele (a lista vai completa); com o CPF, a alteração vale."""
        _r, adesao = self._ate_revisar()
        dep = adesao.dependente_ids
        dep.sudo().cpf = False                                 # o pedido de antes da 2110b
        # FP1/F7: a regra vale para o MAIOR de 18 anos (o menor sem CPF passa)
        dep.sudo().data_nascimento = ADULTO
        sem_cpf = dict(DEP, cpf="", id=dep.id, data_nascimento=ADULTO)
        with self.assertRaisesRegex(UserError, r"^Informe o CPF de Lia Pereira Dias: a partir de "
                                               r"18 anos, o CPF é obrigatório\.$"):
            adesao._gz_salvar_edicao([sem_cpf], aceite=True)
        with self.assertRaisesRegex(UserError, r"mesmo do titular"):
            adesao._gz_salvar_edicao([dict(sem_cpf, cpf=CPF_NOVO)], aceite=True)
        with self.assertRaisesRegex(UserError, r"O mesmo CPF aparece em dois dependentes"):
            adesao._gz_salvar_edicao([dict(sem_cpf, cpf=CPF_LIA), dict(TEO, cpf=CPF_LIA)],
                                     aceite=True)
        r = adesao._gz_salvar_edicao([dict(sem_cpf, cpf=CPF_LIA)], aceite=True)
        self.assertTrue(r["mudou"])
        self.assertEqual(dep.cpf, "91585126080")

    # ── 3 e 5. o alerta e o título da tela das fotos ────────────────────
    def test_tela_das_fotos_alerta_e_titulo(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        unidade = adesao._gz_empresa()._gz_adesao_recepcao()["nome"]
        self.assertEqual(r["fotos"]["aviso"], ALERTA % unidade)
        self.assertNotIn("prazo", r["fotos"]["aviso"])
        self.assertEqual(r["fotos"]["titulo"], "Faltam só 2 fotos")
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        adesao.invalidate_recordset()
        self.assertEqual(adesao._gz_fotos_da_tela()["titulo"], "Falta só 1 foto")
        # RG: a frente e o verso contam como a foto do documento
        adesao.sudo().tipo_documento = "rg"
        self.assertEqual(adesao._gz_fotos_da_tela()["titulo"], "Falta só 1 foto")
        adesao.sudo().foto_documento = _foto().split(",")[1]
        self.assertEqual(adesao._gz_fotos_faltando(), ["foto_documento_verso"])
        self.assertEqual(adesao._gz_fotos_da_tela()["titulo"], "Falta só 1 foto")
        # selfie ligada na unidade: 3
        adesao.sudo().write({"tipo_documento": "cnh", "foto_conta": False, "foto_documento": False})
        self.unidade.gz_adesao_pedir_selfie = True
        self.assertEqual(adesao._gz_fotos_da_tela()["titulo"], "Faltam só 3 fotos")

    def test_enviar_depois_e_levo_na_recepcao_repetem_o_alerta_na_tela_final(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        unidade = adesao._gz_empresa()._gz_adesao_recepcao()["nome"]
        r = self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")
        self.assertTrue(r["ok"], r)
        frases = r["tela"]["frases"]
        self.assertEqual(frases["faltam_aviso"], ALERTA % unidade)
        self.assertNotIn("fica parada", " ".join(frases.values()))
        # a página do gz_sign (QWeb) desenha o mesmo alerta, como alerta
        html = self.env["ir.qweb"]._render("gz_clinica_adesao.tela_final", {"tela": r["tela"]})
        self.assertIn('role="alert"', str(html))
        self.assertIn("data-gz-alerta-documentos", str(html))
        self.assertIn("Atenção: a liberação do seu cadastro", str(html))
