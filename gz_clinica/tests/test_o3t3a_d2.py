# -*- coding: utf-8 -*-
"""Onda 3 do ciclo do contrato, Tempo 3 — 3a (O3T3A, 25/11/2026): D2 LIGADO no núcleo.

"O que precisa assinar" (D2, plano consolidado §7): endereço sem trocar a UC, sexo, a GRAFIA do
nome (decisão (b): só acentos, maiúsculas/minúsculas e espaços) e o contato do dependente mudam
SEM termo — na hora, com o registro do antes e depois: o cadastro gravado com a marca do servidor
`gz_dado_livre`, o evento "Dado do cadastro corrigido (sem termo)" com `gz_mudancas` e a nota na
ficha do titular. A filiação do dependente continua assinando (decisão (a)). O resto (nome que não
é grafia, nascimento, CPF, UC, inclusão, exclusão) segue para o termo como antes.

Família COM CPF. Falham no o2_integra (D2 desligado): lá o endereço ia ao aditivo e nada era
gravado na hora (`_gz_aplicar_dados_livres` não existia).
Rodar: --test-tags gz_o3t3a"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models import alteracao_regra
from odoo.addons.gz_clinica.models.alteracao_contrato import TEXTO_MUDOU_CONTRATO

from .comum import GzClinicaTestCase, marca_do_servidor
from .test_portal_agendar import _cpf


@tagged("post_install", "-at_install", "gz_o3t3a")
class TestO3T3ADadoLivre(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.unidade = cls.env.company
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa O3T3A", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 30.0, "valor_dependente": 15.0,
            "convenio_company_id": cls.unidade.id})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano O3T3A", "convenio_id": cls.coop.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 1, "trocas_periodo_meses": 12, "dependentes_max": 3,
            "quarentena_reinclusao_dias": 0})
        grupos = "base.group_user,base.group_partner_manager"
        cls.recepcao = new_test_user(cls.env, login="o3t3a_recepcao",
                                     groups=grupos + ",gz_clinica.group_recepcao")
        cls.n = 0

    def _cpf_novo(self):
        type(self).n += 1
        return _cpf(733300000 + self.n)

    def _titular(self, nome, uc="80808"):
        pessoa = self._gz_paciente(nome, vat=self._cpf_novo(), phone="48999110000",
                                   street="Rua Velha, 1", city="Cocal do Sul", sexo="M",
                                   data_nascimento=fields.Date.to_date("1980-01-01"))
        vinculo = self.Vinculo.create({"paciente_id": pessoa.id, "convenio_id": self.coop.id,
                                       "numero_identificacao": uc})
        vinculo.gz_registrar_aceite("presencial", "Termo impresso e assinado (o3t3a)")
        return vinculo

    def _dep(self, titular_v, nome, **extra):
        extra.setdefault("vat", self._cpf_novo())
        pessoa = self._gz_paciente(nome, **extra)
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": titular_v.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": titular_v.paciente_id.id,
            "numero_identificacao": titular_v.numero_identificacao})

    def setUp(self):
        super().setUp()
        self.titular = self._titular("Caio Titular Três")
        self.filho = self._dep(self.titular, "Duda Filha Tres",
                               data_nascimento=fields.Date.to_date("2015-03-04"))

    def _aplicar(self, mudancas):
        previa = self.titular._gz_previa_alteracao(mudancas)
        self.assertFalse(previa["erro"], previa["erro"])
        return self.titular.with_user(self.recepcao)._gz_aplicar_alteracao(
            mudancas, versao=previa["versao"], origem="balcao")

    def _correcoes(self):
        return self.Evento.search([("vinculo_id", "=", self.titular.id),
                                   ("tipo", "=", "correcao")])

    # ── a prévia ──────────────────────────────────────────────────────
    def test_d2_esta_ligado(self):
        self.assertTrue(alteracao_regra.D2_LIGADO)

    def test_previa_endereco_e_sexo_sem_termo(self):
        previa = self.titular._gz_previa_alteracao({"titular": {
            "street": "Rua Nova, 9", "sexo": "F"}})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["atos"], [{"tipo": "dado_livre", "quem": "titular",
                                           "campos": ["sexo", "street"], "assina": False}])
        self.assertFalse(previa["precisa_assinar"])
        self.assertEqual(previa["termos"], [], "nenhum termo (a ponte também diz nenhum)")
        self.assertNotIn("aditivo", previa["plano"], "o endereço não vai ao aditivo")
        self.assertEqual([(l["campo"], l["antes"], l["depois"])
                          for l in previa["plano"]["dados_livres"]],
                         [("sexo", "M", "F"), ("street", "Rua Velha, 1", "Rua Nova, 9")])
        self.assertEqual(previa["sem_termo"], previa["plano"]["dados_livres"])
        self.assertIn("mudam na hora, sem termo", " ".join(previa["frases"]))
        self.assertEqual(self.titular.paciente_id.street, "Rua Velha, 1", "a prévia não grava")

    # ── a aplicação ───────────────────────────────────────────────────
    def test_aplicar_grava_endereco_e_sexo_com_registro(self):
        antes = self.Evento.search_count([("vinculo_id", "=", self.titular.id)])
        resultado = self._aplicar({"titular": {"street": "Rua Nova, 9", "sexo": "F"}})
        titular = self.titular.paciente_id
        self.assertEqual((titular.street, titular.sexo), ("Rua Nova, 9", "F"),
                         "D2: o dado livre vale na hora")
        evento = self._correcoes()
        self.assertEqual(len(evento), 1, "um evento só (a ficha não registra de novo)")
        self.assertEqual(self.Evento.search_count([("vinculo_id", "=", self.titular.id)]),
                         antes + 1, "nenhum evento de aditivo")
        self.assertEqual(sorted(evento.sudo().gz_mudancas, key=lambda m: m["campo"]), [
            {"paciente_id": titular.id, "campo": "sexo", "antes": "M", "depois": "F"},
            {"paciente_id": titular.id, "campo": "street", "antes": "Rua Velha, 1",
             "depois": "Rua Nova, 9"}])
        self.assertEqual(evento.usuario_id, self.recepcao)
        self.assertIn("Sem termo (D2)", evento.motivo)
        self.assertIn("Gestão de Contratos", evento.motivo)
        self.assertEqual(resultado["dados_livres_gravados"], evento.sudo().gz_mudancas)
        nota = titular.message_ids.filtered(lambda m: "sem termo" in (m.body or ""))
        self.assertTrue(nota, "a nota na ficha do titular")
        self.assertNotIn("Rua Nova", nota[0].body, "a nota leva os rótulos, não os valores")

    def test_grafia_do_nome_sem_termo_abreviar_assina(self):
        resultado = self._aplicar({"dependentes": {self.filho.id: {"name": "DUDA FILHA TRÊS"}}})
        self.assertEqual(self.filho.paciente_id.name, "DUDA FILHA TRÊS")
        self.assertFalse(resultado["precisa_assinar"])
        self.assertEqual(self._correcoes().sudo().gz_mudancas[0]["campo"], "name")
        abreviado = self.titular._gz_previa_alteracao({"dependentes": {self.filho.id: {
            "name": "Duda F. Tres"}}})
        self.assertEqual([a["tipo"] for a in abreviado["atos"]], ["correcao"],
                         "decisão (b): abreviar é correção com assinatura")
        self.assertIn("aditivo", abreviado["plano"])
        titular = self.titular._gz_previa_alteracao({"titular": {"name": "caio titular tres"}})
        self.assertEqual(titular["atos"], [{"tipo": "dado_livre", "quem": "titular",
                                            "campos": ["name"], "assina": False}])

    def test_grafia_e_nascimento_nao_sao_outra_pessoa(self):
        """Com o D2, a grafia não conta como identidade: grafia + nascimento = correção (o
        nascimento) + dado livre (o nome) — no T1-T2 era "Trocar por outra pessoa"."""
        mudancas = {"dependentes": {self.filho.id: {"name": "duda filha tres",
                                                    "data_nascimento": "2015-03-05"}}}
        resultado = self._aplicar(mudancas)
        self.assertEqual(self.filho.paciente_id.name, "duda filha tres", "o nome: na hora")
        self.assertEqual(str(self.filho.paciente_id.data_nascimento), "2015-03-04",
                         "o nascimento: no aditivo, quando o titular assinar")
        self.assertEqual(resultado["plano"]["aditivo"]["dependentes"],
                         {str(self.filho.id): {"data_nascimento": "2015-03-05"}})
        self.assertTrue(resultado["precisa_assinar"])

    def test_misto_livre_na_hora_e_o_resto_no_plano(self):
        resultado = self._aplicar({"titular": {"street": "Rua Nova, 9",
                                               "data_nascimento": "1980-01-02"}})
        titular = self.titular.paciente_id
        self.assertEqual(titular.street, "Rua Nova, 9")
        self.assertEqual(str(titular.data_nascimento), "1980-01-01", "o nascimento assina")
        self.assertEqual(resultado["plano"]["aditivo"]["titular"], {"data_nascimento": "1980-01-02"})
        self.assertEqual(resultado["plano"]["aditivo"]["rotulos"], ["nascimento"])

    def test_filiacao_do_dependente_continua_assinando(self):
        """Decisão (a): a filiação está impressa no termo."""
        resultado = self._aplicar({"dependentes": {self.filho.id: {"gz_nome_mae": "Rosa Tres"}}})
        self.assertEqual(resultado["atos"][0]["tipo"], "correcao")
        self.assertTrue(resultado["atos"][0]["assina"])
        self.assertFalse(self.filho.paciente_id.gz_nome_mae, "nada gravado na hora")
        self.assertFalse(self._correcoes())

    def test_contato_do_dependente_e_livre(self):
        resultado = self._aplicar({"dependentes": {self.filho.id: {
            "phone": "(48) 99888-7766", "email": "Duda@Exemplo.com"}}})
        self.assertEqual(resultado["atos"], [{"tipo": "dado_livre", "quem": self.filho.id,
                                              "campos": ["phone", "email"], "assina": False}])
        pessoa = self.filho.paciente_id
        self.assertEqual((pessoa.phone, pessoa.email), ("(48) 99888-7766", "duda@exemplo.com"))
        self.assertEqual({m["campo"] for m in self._correcoes().sudo().gz_mudancas},
                         {"phone", "email"})
        for errado, texto in (({"email": "duda@"}, "Confira o e-mail"),
                              ({"phone": "9988"}, "Confira o celular")):
            with self.subTest(errado=errado):
                previa = self.titular._gz_previa_alteracao({"dependentes": {
                    self.filho.id: errado}})
                self.assertIn(texto, previa["erro"])

    def test_contato_de_dependente_que_e_titular_nao_muda_aqui(self):
        # a filha também é titular de um contrato em OUTRO convênio: o contato dela é protegido
        outra = self.env["res.partner"].create({
            "name": "Outra Cooperativa O3T3A", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 30.0, "valor_dependente": 15.0,
            "convenio_company_id": self.unidade.id})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Outra O3T3A", "convenio_id": outra.id,
            "vigencia_inicio": "2020-01-01"})
        # obra 0512 (Q47): a filha (11 anos) só é titular como LEGADO — gravada pelo caminho de
        # sistema, antes da regra do titular adulto
        self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": self.filho.paciente_id.id, "convenio_id": outra.id,
            "numero_identificacao": "91919"})
        self.assertTrue(self.filho.paciente_id._gz_contato_protegido(), "cenário")
        previa = self.titular._gz_previa_alteracao({"dependentes": {self.filho.id: {
            "phone": "48999887766"}}})
        self.assertIn("Atualizar contato", previa["erro"])

    def test_versao_velha_nao_grava_nada(self):
        mudancas = {"titular": {"street": "Rua Nova, 9"}}
        previa = self.titular._gz_previa_alteracao(mudancas)
        self.filho.paciente_id.name = "Duda Outra Tres"
        with self.assertRaises(UserError) as recusa:
            self.titular.with_user(self.recepcao)._gz_aplicar_alteracao(
                mudancas, versao=previa["versao"])
        self.assertEqual(str(recusa.exception.args[0]), TEXTO_MUDOU_CONTRATO)
        self.assertEqual(self.titular.paciente_id.street, "Rua Velha, 1")
        self.assertFalse(self._correcoes())

    def test_plano_forjado_nao_grava(self):
        """O `_gz_aplicar_dados_livres` confere cada linha de novo: só os campos da lista, nome só
        de grafia, pessoa da família."""
        outro = self._titular("Nei Outro Tres", uc="70707")
        casos = [
            {"quem": "titular", "campo": "data_nascimento", "depois": "2000-01-01"},
            {"quem": "titular", "campo": "vat", "depois": "00000000000"},
            {"quem": "titular", "campo": "name", "depois": "Outro Nome Qualquer"},
            {"quem": self.filho.id, "campo": "gz_nome_mae", "depois": "Mãe Forjada"},
            {"quem": outro.id, "campo": "name", "depois": "NEI OUTRO TRES"},
        ]
        for linha in casos:
            with self.subTest(linha=linha), self.assertRaises(UserError):
                self.titular._gz_aplicar_dados_livres({"dados_livres": [linha]})
        self.assertEqual(str(self.titular.paciente_id.data_nascimento), "1980-01-01")
        self.assertFalse(self._correcoes())
