# -*- coding: utf-8 -*-
"""Família única: uma primitiva para os vínculos da família (tarefa T5).

**O defeito (12/10/2026).** A família tinha dois critérios. O portal, a
fatura, o voucher e a regra de acesso liam `gz_dependente_ids`
(`_compute_gz_familia`, que exigia titularidade "dependente"); a
mensalidade lia `gz_familia_do_titular` (que só olhava o `titular_id`).
Um vínculo com titular e titularidade vazia entrava na mensalidade e
ficava fora do portal. Agora:

* critério único: vínculo ATIVO com `titular_id = X` e `paciente_id ≠ X`
  (`gz.clinica.paciente.convenio._gz_vinculos_familia`), e as leituras
  da família são camadas finas sobre ele;
* `titular_id` preenchido SE E SOMENTE SE dependente — no ORM, com
  mensagem, e no banco (constraint `_titular_so_de_dependente`).

Vermelhos (falham na tag `onda0`):

1. `test_vermelho_1_titular_so_em_dependente`
2. `test_vermelho_2_mesma_familia_nas_duas_leituras`
3. `test_primitiva_criterio_unico` — contrato novo (§3.4); na onda0 a
   primitiva não existe.

Rodar: --test-tags gz_up_t5
"""
from contextlib import contextmanager

import psycopg2

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import SQL, mute_logger

from .comum import GzClinicaTestCase

#: Nome da constraint no banco: `<tabela>_<atributo sem o "_">`.
RESTRICAO = "gz_clinica_paciente_convenio_titular_so_de_dependente"


def _cpf(numero):
    """CPF válido a partir de 9 dígitos (fixtures de família COM CPF)."""
    digitos = [int(c) for c in "%09d" % numero]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t5")
class TestFamiliaUnica(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa (família única)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        cls.outro = cls.env["res.partner"].create({
            "name": "Outro convênio (família única)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 50.0,
            "valor_dependente": 25.0})
        cls.titular = cls._gz_paciente("Tânia Titular (T5)", vat=_cpf(731000001))
        cls.filho = cls._gz_paciente("Fábio Filho (T5)", vat=_cpf(731000002))
        cls.filha = cls._gz_paciente("Flávia Filha (T5)", vat=_cpf(731000003))
        cls.v_tit = cls.Vinculo.create({
            "paciente_id": cls.titular.id, "convenio_id": cls.coop.id,
            "numero_identificacao": "UC-T5"})
        cls.v_filho = cls._dep(cls.filho)

    @classmethod
    def _dep(cls, pessoa, titular=None, convenio=None, uc="UC-T5"):
        return cls.Vinculo.create({
            "paciente_id": pessoa.id,
            "convenio_id": (convenio or cls.coop).id,
            "tipo_titularidade": "dependente",
            "titular_id": (titular or cls.titular).id,
            "numero_identificacao": uc})

    def _sql_recusado(self, consulta, parametros):
        """Executa direto no banco e exige a recusa da constraint."""
        self.env.flush_all()
        with mute_logger("odoo.sql_db"), \
                self.assertRaises(psycopg2.errors.CheckViolation) as erro:
            with self.env.cr.savepoint():
                self.env.cr.execute(consulta, parametros, log_exceptions=False)
        self.assertEqual(erro.exception.diag.constraint_name, RESTRICAO)

    # ══ Vermelho 1 ═════════════════════════════════════════════════════
    def test_vermelho_1_titular_so_em_dependente(self):
        """Titular preenchido SE E SOMENTE SE dependente.

        Na onda0 a titularidade VAZIA com titular passava (o
        `_check_titularidade` só olhava "titular" e "dependente"), e
        pelo banco nada era conferido. Cada caminho abaixo era aceito."""
        # (a) ORM: titularidade vazia com titular — recusada, com mensagem.
        with self.assertRaisesRegex(ValidationError, "não está marcada como DEPENDENTE"):
            self.Vinculo.create({
                "paciente_id": self.filha.id, "convenio_id": self.coop.id,
                "tipo_titularidade": False, "titular_id": self.titular.id,
                "numero_identificacao": "UC-T5"})
        # (b) Banco (importação, script): o vínculo do TITULAR ganha titular.
        self._sql_recusado(
            "UPDATE gz_clinica_paciente_convenio SET titular_id = %s "
            "WHERE id = %s", (self.filho.id, self.v_tit.id))
        # (c) Banco: titularidade vazia com titular.
        self._sql_recusado(
            "UPDATE gz_clinica_paciente_convenio SET tipo_titularidade = NULL "
            "WHERE id = %s", (self.v_filho.id,))
        # (d) Banco: dependente sem titular.
        self._sql_recusado(
            "UPDATE gz_clinica_paciente_convenio SET titular_id = NULL "
            "WHERE id = %s", (self.v_filho.id,))
        # (e) Na ficha, voltar para TITULAR limpa o titular, que some da
        #     tela (`paciente_views.xml`) — senão o erro seria sobre um
        #     campo invisível.
        rascunho = self.Vinculo.new({
            "paciente_id": self.filha.id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-T5"})
        rascunho.tipo_titularidade = "titular"
        rascunho._onchange_tipo_titularidade()
        self.assertFalse(rascunho.titular_id)
        # Nada disso mexeu na família.
        self.assertEqual(self.titular.gz_dependente_ids, self.filho)

    @contextmanager
    def _recusado(self, texto):
        """`assertRaises` do Odoo (com savepoint: na onda0 o `create`
        gravava ANTES de recusar, e o vínculo ficava para o passo
        seguinte) e a MENSAGEM conferida."""
        with self.assertRaises(ValidationError) as recusa:
            yield
        self.assertIn(texto, str(recusa.exception))

    def test_titular_com_titular_continua_recusado_pelo_orm(self):
        """O que já era recusado continua — com a MESMA mensagem, e não
        com o erro cru do banco (no `create` o Odoo grava antes de
        validar)."""
        with self._recusado("marcado como TITULAR"):
            self.Vinculo.create({
                "paciente_id": self.filha.id, "convenio_id": self.coop.id,
                "tipo_titularidade": "titular", "titular_id": self.titular.id,
                "numero_identificacao": "UC-T5"})
        with self._recusado("Informe o titular"):
            self.Vinculo.create({
                "paciente_id": self.filha.id, "convenio_id": self.coop.id,
                "tipo_titularidade": "dependente",
                "numero_identificacao": "UC-T5"})
        # Sem titularidade informada vale o padrão (titular): titular junto
        # é recusado pela mensagem do ORM, não pelo erro cru do banco.
        with self._recusado("marcado como TITULAR"):
            self.Vinculo.create({
                "paciente_id": self.filha.id, "convenio_id": self.coop.id,
                "titular_id": self.titular.id,
                "numero_identificacao": "UC-T5"})
        with self._recusado("marcado como TITULAR"):
            self.v_tit.titular_id = self.filho

    # ══ Vermelho 2 ═════════════════════════════════════════════════════
    def test_vermelho_2_mesma_familia_nas_duas_leituras(self):
        """`_compute_gz_familia` e `gz_familia_do_titular` devolvem a
        MESMA família — também com o vínculo que hoje as separa.

        O vínculo legado: titular preenchido e titularidade vazia,
        gravado antes da constraint. É o banco em que o upgrade não
        conseguiu criá-la — o Odoo só AVISA (`Registry.post_constraint`
        e `finalize_constraints`), e os dados ficam. Aqui a constraint é
        retirada dentro da transação do teste (o rollback a devolve)."""
        self.env.flush_all()
        self.env.cr.execute(SQL(
            "ALTER TABLE gz_clinica_paciente_convenio DROP CONSTRAINT IF EXISTS %s",
            SQL.identifier(RESTRICAO)))
        self.env.cr.execute(
            "UPDATE gz_clinica_paciente_convenio SET tipo_titularidade = NULL "
            "WHERE id = %s", (self.v_filho.id,))
        self.env.invalidate_all()

        familia = self.Vinculo.gz_familia_do_titular(self.titular)
        self.assertEqual(
            self.titular.gz_dependente_ids, familia.paciente_id - self.titular,
            "Portal e mensalidade enxergam a mesma família")
        self.assertEqual(self.filho.gz_titular_familia_id, self.titular)
        self.assertEqual(
            set(self.filho.gz_familia_ids()),
            set(self.Vinculo.gz_familia_do_titular(self.filho).paciente_id.ids),
            "O dependente vê a mesma família que o titular")
        self.assertEqual(self.titular.gz_familia_count, len(familia) - 1)
        self.assertEqual(
            familia - self.v_tit, self.Vinculo._gz_vinculos_familia(self.titular),
            "As leituras são camadas finas sobre a primitiva")

    def test_leituras_coincidem_em_dados_integros(self):
        """Família de verdade: um ativo, um que saiu, um aguardando
        aprovação, e o titular com outra família noutro convênio."""
        saiu = self._dep(self._gz_paciente("Sérgio Saiu (T5)", vat=_cpf(731000004)))
        saiu.ativo = False
        aguardando = self.Vinculo._gz_incluir_dependentes(
            self.v_tit, [{"nome": "Ana Aguarda (T5)", "cpf": _cpf(731000005)}],
            origem="autoatendimento", ativo=False)
        self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.outro.id,
            "numero_identificacao": "CART-T5"})
        de_la = self._dep(self.filha, convenio=self.outro, uc="CART-T5")

        familia = self.Vinculo.gz_familia_do_titular(self.titular, self.coop)
        self.assertEqual(familia, self.v_tit | self.v_filho)
        self.assertEqual(self.titular.gz_dependente_ids, self.filho | self.filha,
                         "O portal vê os dependentes dos dois convênios")
        self.assertEqual(
            (self.Vinculo.gz_familia_do_titular(self.titular, self.coop)
             | self.Vinculo.gz_familia_do_titular(self.titular, self.outro)
             ).paciente_id - self.titular,
            self.titular.gz_dependente_ids)
        self.assertEqual(self.titular.gz_familia_count, 3,
                         "Ativos e aguardando, em qualquer convênio")
        self.assertEqual(set(self.filha.gz_familia_ids()),
                         {self.titular.id, self.filho.id, self.filha.id})
        self.assertEqual(
            self.Vinculo.gz_mensalidade_da_familia(self.titular, self.coop)["total"],
            36.0 + 18.0, "Quem saiu e quem aguarda não pagam")
        self.assertNotIn(aguardando.paciente_id, self.titular.gz_dependente_ids)
        self.assertNotIn(saiu.paciente_id, self.titular.gz_dependente_ids)
        self.assertTrue(de_la.ativo)

    def test_titular_que_sai_leva_a_familia_pela_primitiva(self):
        """A cascata usa a mesma família: sai quem a primitiva devolve."""
        self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.outro.id,
            "numero_identificacao": "CART-T5"})
        de_la = self._dep(self.filha, convenio=self.outro, uc="CART-T5")
        self.v_tit.ativo = False
        self.assertFalse(self.v_filho.ativo)
        self.assertTrue(de_la.ativo, "A família do outro convênio fica")
        self.assertEqual(self.titular.gz_dependente_ids, self.filha)

    # ══ A primitiva ════════════════════════════════════════════════════
    def test_primitiva_criterio_unico(self):
        """Vínculo ATIVO com `titular_id = X` e `paciente_id ≠ X`."""
        Vinc = self.Vinculo
        self.assertEqual(Vinc._gz_vinculos_familia(self.titular), self.v_filho)
        self.assertFalse(Vinc._gz_vinculos_familia(self.env["res.partner"]))
        self.assertFalse(Vinc._gz_vinculos_familia(self.filho),
                         "Dependente não tem família própria aqui")

        # Convênio: vazio = todos; informado = só ele.
        self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.outro.id,
            "numero_identificacao": "CART-T5"})
        de_la = self._dep(self.filha, convenio=self.outro, uc="CART-T5")
        self.assertEqual(Vinc._gz_vinculos_familia(self.titular),
                         self.v_filho | de_la)
        self.assertEqual(Vinc._gz_vinculos_familia(self.titular, self.coop),
                         self.v_filho)
        self.assertEqual(Vinc._gz_vinculos_familia(self.titular, self.outro), de_la)

        # Pendentes só quando pedidos; quem saiu, nunca.
        aguardando = Vinc._gz_incluir_dependentes(
            self.v_tit, [{"nome": "Ana Aguarda (T5)", "cpf": _cpf(731000005)}],
            origem="autoatendimento", ativo=False)
        saiu = self._dep(self._gz_paciente("Sérgio Saiu (T5)", vat=_cpf(731000004)))
        saiu.ativo = False
        self.assertNotIn(aguardando, Vinc._gz_vinculos_familia(self.titular))
        com_pendentes = Vinc._gz_vinculos_familia(
            self.titular, self.coop, incluir_pendentes=True)
        self.assertEqual(com_pendentes, self.v_filho | aguardando)
        self.assertNotIn(saiu, com_pendentes)

        # Vários titulares de uma vez (os computes chamam assim).
        outra_tit = self._gz_paciente("Olga Outra (T5)", vat=_cpf(731000006))
        self.Vinculo.create({
            "paciente_id": outra_tit.id, "convenio_id": self.coop.id,
            "numero_identificacao": "UC-T5-B"})
        neto = self._dep(self._gz_paciente("Nico (T5)", vat=_cpf(731000007)),
                         titular=outra_tit, uc="UC-T5-B")
        self.assertEqual(
            Vinc._gz_vinculos_familia(self.titular | outra_tit, self.coop),
            self.v_filho | neto)

        # O vínculo legado "titular de si mesmo" nunca entra.
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE gz_clinica_paciente_convenio SET titular_id = paciente_id "
            "WHERE id = %s", (neto.id,))
        self.env.invalidate_all()
        self.assertFalse(Vinc._gz_vinculos_familia(neto.paciente_id))

        # Busca com sudo, mas devolve no ambiente de quem chamou.
        admin = self.env.ref("base.user_admin")
        do_admin = Vinc.with_user(admin)._gz_vinculos_familia(self.titular)
        self.assertEqual(do_admin, self.v_filho | de_la)
        self.assertEqual(do_admin.env.uid, admin.id)
        self.assertFalse(do_admin.env.su)
