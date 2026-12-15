# -*- coding: utf-8 -*-
"""Alerta de alergia, consentimento e pré-autorização.

**A lacuna que motivou tudo isto.** A alergia já era cadastrada em dois
lugares — `res.partner.alergias` e os campos `anam_alergia_*` da
triagem — e a prescrição **não consultava nenhum**. Paciente com
alergia a penicilina marcada na triagem podia receber amoxicilina sem
aviso nenhum.

Os três módulos de clínica examinados também não cruzam: o `inom` tem
um `allergy_warning` de texto livre, digitado à mão. Pior que não ter,
porque parece proteção e depende de alguém lembrar.

**A propriedade central** está em `test_penicilina_dispara_alerta`. E a
oposta, igualmente importante, em `test_sem_alergia_nao_alerta`: alerta
que sempre aparece deixa de ser lido, e aí a proteção se perde por
excesso em vez de por falta.
"""
from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_alergia")
class TestAlertaAlergia(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Prescricao = cls.env["gz.clinica.prescricao"]
        cls.Substancia = cls.env["gz.clinica.substancia.alergenica"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Alérgico", "is_paciente": True})
        # Mesmo motivo dos outros: `search([], limit=1)` pode devolver
        # quem não é profissional de saúde.
        cls.profissional = cls._gz_profissional()
        # A tabela é editável e pode vir vazia numa base nova.
        cls.penicilina = cls.Substancia.create({
            "name": "Penicilina (teste)",
            "grupo": "penicilina",
            "termos": "amoxicilina\namoxil\nampicilina\nbenzetacil",
        })


    def _prescricao(self, medicamento, consulta=None):
        return self.Prescricao.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.profissional.id if self.profissional
            else False,
            "consulta_id": consulta.id if consulta else False,
            "item_ids": [(0, 0, {"medicamento": medicamento})],
        })

    def _consulta_com_triagem(self, **alergias):
        Consulta = self.env["gz.clinica.consulta"]
        Triagem = self.env["gz.clinica.triagem"]
        consulta = Consulta.create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "profissional_id": self._gz_profissional().id,
        })
        Triagem.create(dict({"consulta_id": consulta.id}, **alergias))
        return consulta

    # ── A propriedade central ─────────────────────────────────────────

    def test_penicilina_dispara_alerta(self):
        """O caso que passava direto: alergia marcada, amoxicilina
        prescrita, nenhum aviso."""
        consulta = self._consulta_com_triagem(anam_alergia_penicilina=True)
        prescricao = self._prescricao("Amoxicilina 500mg", consulta)
        self.assertTrue(
            prescricao.gz_tem_alerta_alergia,
            "Amoxicilina em paciente alérgico a penicilina tem que "
            "alertar — era exatamente isto que não acontecia.")

    def test_o_alerta_diz_qual_medicamento(self):
        """"Verifique alergias" não ajuda ninguém. O nome do
        medicamento e o da alergia, sim."""
        consulta = self._consulta_com_triagem(anam_alergia_penicilina=True)
        prescricao = self._prescricao("Amoxil 875mg", consulta)
        texto = prescricao.gz_alerta_alergia or ""
        self.assertIn("Amoxil", texto)
        self.assertIn("penicilina", texto)

    def test_alerta_nao_afirma_seguranca(self):
        """A busca é por nome e não é exaustiva. Dizer "seguro" seria
        pior que não alertar."""
        consulta = self._consulta_com_triagem(anam_alergia_penicilina=True)
        texto = self._prescricao("Amoxicilina", consulta).gz_alerta_alergia
        self.assertIn("não é exaustiva", texto)

    # ── E o excesso, que também quebra a proteção ─────────────────────

    def test_sem_alergia_nao_alerta(self):
        """Alerta que sempre aparece deixa de ser lido."""
        consulta = self._consulta_com_triagem(anam_alergia_penicilina=False)
        prescricao = self._prescricao("Amoxicilina 500mg", consulta)
        self.assertFalse(prescricao.gz_tem_alerta_alergia)

    def test_medicamento_de_outro_grupo_nao_alerta(self):
        """Alergia a penicilina não contraindica dipirona."""
        consulta = self._consulta_com_triagem(anam_alergia_penicilina=True)
        prescricao = self._prescricao("Dipirona 500mg", consulta)
        self.assertFalse(prescricao.gz_tem_alerta_alergia)

    def test_palavra_curta_nao_gera_falso_positivo(self):
        """"de", "ao" casariam com quase tudo — e o alerta apareceria em
        toda prescrição."""
        self.paciente.alergias = "de ao a"
        prescricao = self._prescricao("Dipirona 500mg")
        self.assertFalse(prescricao.gz_tem_alerta_alergia)

    # ── Normalização ──────────────────────────────────────────────────

    def test_acento_e_caixa_nao_atrapalham(self):
        """"Anestésico" e "anestesico" precisam casar."""
        self.Substancia.create({
            "name": "Lidocaína (teste)", "grupo": "anestesico",
            "termos": "lidocaina\nxylestesin"})
        consulta = self._consulta_com_triagem(anam_alergia_anestesico=True)
        prescricao = self._prescricao("LIDOCAÍNA 2%", consulta)
        self.assertTrue(prescricao.gz_tem_alerta_alergia)

    def test_alergia_do_cadastro_tambem_vale(self):
        """Sem triagem, o texto livre do cadastro ainda protege."""
        self.paciente.alergias = "amoxicilina"
        prescricao = self._prescricao("Amoxicilina 500mg")
        self.assertTrue(prescricao.gz_tem_alerta_alergia)
        self.assertIn("cadastro", prescricao.gz_alerta_alergia)

    # ── Decisão registrada ────────────────────────────────────────────

    def test_confirmar_registra_no_chatter(self):
        """Sem registro, o alerta seria enfeite: ninguém saberia depois
        se foi lido. Com ele, a prescrição vira decisão documentada."""
        consulta = self._consulta_com_triagem(anam_alergia_penicilina=True)
        prescricao = self._prescricao("Amoxicilina", consulta)
        prescricao.action_gz_confirmar_apesar_da_alergia()
        corpo = " ".join(prescricao.message_ids.mapped("body"))
        self.assertIn("Amoxicilina", corpo)

    def test_confirmar_sem_alerta_nao_polui_o_chatter(self):
        prescricao = self._prescricao("Dipirona")
        antes = len(prescricao.message_ids)
        prescricao.action_gz_confirmar_apesar_da_alergia()
        self.assertEqual(len(prescricao.message_ids), antes)


@tagged("post_install", "-at_install", "gz_alergia")
class TestConsentimento(GzClinicaTestCase):
    """Termo de consentimento.

    Com **menor de idade** o consentimento não é do paciente, é de quem
    responde por ele — e um termo que não identifica quem assinou nem
    por que podia não protege ninguém.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Termo = cls.env["gz.clinica.consentimento"]
        cls.adulto = cls.env["res.partner"].create({
            "name": "Adulto", "is_paciente": True,
            "data_nascimento": "1985-05-10"})
        cls.menor = cls.env["res.partner"].create({
            "name": "Menor", "is_paciente": True,
            "data_nascimento": fields.Date.subtract(
                fields.Date.context_today(cls.env["res.partner"]),
                years=10)})

    def test_menor_exige_responsavel(self):
        termo = self.Termo.create({
            "paciente_id": self.menor.id, "descricao": "Extração"})
        self.assertTrue(termo.exige_responsavel)

    def test_adulto_nao_exige(self):
        termo = self.Termo.create({
            "paciente_id": self.adulto.id, "descricao": "Extração"})
        self.assertFalse(termo.exige_responsavel)

    def test_assinar_menor_sem_responsavel_e_recusado(self):
        """O caso em que o termo mais importa."""
        termo = self.Termo.create({
            "paciente_id": self.menor.id, "descricao": "Extração"})
        with self.assertRaises(ValidationError) as ctx:
            termo.write({"estado": "assinado"})
        self.assertIn("responsável legal", str(ctx.exception))

    def test_assinar_sem_documento_e_recusado(self):
        """Consentimento sem documento é afirmação sem prova."""
        termo = self.Termo.create({
            "paciente_id": self.adulto.id, "descricao": "Extração"})
        with self.assertRaises(UserError) as ctx:
            termo.action_assinar()
        self.assertIn("sem documento", str(ctx.exception))

    def test_vencido_expira_no_cron(self):
        """Termo vencido continuando como assinado faria a consulta
        "há consentimento válido?" responder errado."""
        hoje = fields.Date.context_today(self.Termo)
        termo = self.Termo.create({
            "paciente_id": self.adulto.id, "descricao": "Extração",
            "estado": "assinado",
            "valido_ate": fields.Date.subtract(hoje, days=1)})
        self.Termo._cron_expirar()
        self.assertEqual(termo.estado, "expirado")

    def test_consulta_de_validade_ignora_expirado(self):
        hoje = fields.Date.context_today(self.Termo)
        self.Termo.create({
            "paciente_id": self.adulto.id, "descricao": "X",
            "estado": "assinado",
            "valido_ate": fields.Date.subtract(hoje, days=1)})
        self.Termo._cron_expirar()
        self.assertFalse(
            self.Termo.gz_tem_consentimento_valido(self.adulto))

    def test_revogar_preserva_o_historico(self):
        """Revogar não apaga: houve consentimento, e foi retirado."""
        termo = self.Termo.create({
            "paciente_id": self.adulto.id, "descricao": "X",
            "estado": "assinado"})
        termo.action_revogar()
        self.assertEqual(termo.estado, "revogado")
        self.assertTrue(termo.exists())


@tagged("post_install", "-at_install", "gz_alergia")
class TestPreAutorizacao(GzClinicaTestCase):
    """Pré-autorização de convênio.

    Procedimento feito sem senha vira glosa — e a descoberta vem semanas
    depois, no retorno da remessa.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Aut = cls.env["gz.clinica.pre.autorizacao"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Convênio", "is_paciente": True})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Teste", "is_company": True,
            "is_convenio": True})

    def _autorizacao(self, **extra):
        return self.Aut.create(dict({
            "paciente_id": self.paciente.id,
            "convenio_id": self.convenio.id,
            "valor_solicitado": 1000.0,
        }, **extra))

    def test_solicitar_agenda_a_cobranca(self):
        """Convênio que não responde é o caso comum, e quem precisa
        cobrar é a clínica."""
        antes = self.env["mail.activity"].search_count([])
        self._autorizacao().action_solicitar()
        self.assertGreater(
            self.env["mail.activity"].search_count([]), antes)

    def test_autorizar_sem_numero_e_recusado(self):
        """Sem o número, o convênio glosa mesmo tendo autorizado."""
        aut = self._autorizacao()
        with self.assertRaises(UserError) as ctx:
            aut.action_autorizar()
        self.assertIn("número da autorização", str(ctx.exception))

    def test_autorizacao_parcial_e_sinalizada(self):
        """A diferença não será paga — e é melhor combinar com o
        paciente antes do procedimento."""
        aut = self._autorizacao(
            numero_autorizacao="123", valor_autorizado=600.0)
        aut.action_autorizar()
        self.assertEqual(aut.estado, "parcial")
        corpo = " ".join(aut.message_ids.mapped("body"))
        self.assertIn("parcialmente", corpo)

    def test_negar_sem_motivo_e_recusado(self):
        """O motivo é o que permite recorrer."""
        aut = self._autorizacao()
        with self.assertRaises(UserError):
            aut.action_negar()

    def test_vencida_expira_e_avisa(self):
        hoje = fields.Date.context_today(self.Aut)
        aut = self._autorizacao(
            estado="autorizado", numero_autorizacao="999",
            validade=fields.Date.subtract(hoje, days=1))
        self.Aut._cron_expirar()
        self.assertEqual(aut.estado, "expirado")
        corpo = " ".join(aut.message_ids.mapped("body"))
        # Convênio de desconto (A9, integrador da onda 1): sem "glosa".
        self.assertIn("sem o desconto do convênio", corpo)
        self.assertNotRegex(corpo, r"(?i)glos[ae]|operadora")

    def test_consulta_de_vigencia_ignora_expirada(self):
        hoje = fields.Date.context_today(self.Aut)
        self._autorizacao(
            estado="autorizado", numero_autorizacao="999",
            validade=fields.Date.subtract(hoje, days=1))
        self.Aut._cron_expirar()
        self.assertFalse(self.Aut.gz_autorizacao_vigente(
            self.paciente, self.convenio))


class TestConsentimentoAssinaturaSemDependencia(GzClinicaTestCase):
    """A clínica assina sem depender do gz_sign — 07/09/2026.

    O `gz_clinica_sign` existia só para fazer `_inherit` do
    `gz.sign.mixin` no termo. Isso obrigava um módulo a depender do
    outro, e a clínica é justamente o que precisa poder ficar de fora:
    nem toda empresa é clínica, mas toda empresa assina contrato.

    Agora os ganchos são métodos comuns e o `gz.sign.servico` os
    encontra por `hasattr`. Sem o gz_sign, o termo continua
    funcionando — só não assina eletronicamente.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Termo = cls.env["gz.clinica.consentimento"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Assina", "is_paciente": True,
            "email": "pa@test.local", "vat": "12345678909",
            "data_nascimento": "1980-01-01"})

    def test_clinica_nao_declara_gz_sign(self):
        """A amarra que não pode existir."""
        import ast
        import os
        caminho = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "__manifest__.py")
        with open(caminho) as fh:
            manifest = ast.literal_eval(fh.read())
        self.assertNotIn(
            "gz_sign", manifest.get("depends", []),
            "A clínica não pode depender do gz_sign — assinar é "
            "opcional, a clínica é opcional, e nenhum dos dois "
            "arrasta o outro")

    def test_termo_nao_herda_o_mixin(self):
        """Os ganchos são métodos comuns, não herança."""
        termo = self.Termo.create({
            "paciente_id": self.paciente.id, "descricao": "Teste"})
        self.assertNotIn(
            "gz_sign_state", termo._fields,
            "Herdar o mixin traria de volta a dependência")
        for gancho in ("_gz_sign_signatarios", "_gz_sign_documento",
                       "_gz_sign_concluido", "_gz_sign_assunto"):
            self.assertTrue(hasattr(termo, gancho),
                            "Gancho %s ausente" % gancho)

    def test_signatarios_paciente_adulto(self):
        termo = self.Termo.create({
            "paciente_id": self.paciente.id, "descricao": "Teste"})
        assinantes = termo._gz_sign_signatarios()
        self.assertEqual(len(assinantes), 1)
        self.assertEqual(assinantes[0]["partner_id"], self.paciente.id)

    def test_menor_leva_responsavel_junto(self):
        menor = self.env["res.partner"].create({
            "name": "Menor Assina", "is_paciente": True,
            "data_nascimento": fields.Date.subtract(
                fields.Date.context_today(self.env["res.partner"]),
                years=8)})
        termo = self.Termo.create({
            "paciente_id": menor.id, "descricao": "Extração",
            "responsavel_nome": "Mãe do Menor",
            "responsavel_documento": "98765432100",
            "responsavel_parentesco": "mae"})
        assinantes = termo._gz_sign_signatarios()
        self.assertEqual(len(assinantes), 2,
                         "Menor: paciente E responsável assinam")

    def test_badge_funciona_com_ou_sem_gz_sign(self):
        termo = self.Termo.create({
            "paciente_id": self.paciente.id, "descricao": "Teste"})
        # Não pode estourar em nenhum dos dois cenários.
        estado = termo.gz_assinatura_estado
        esperado = ("nenhum" if "gz.sign.servico" in self.env
                    else "indisponivel")
        self.assertEqual(estado, esperado)

    def test_botao_recusa_claro_sem_gz_sign(self):
        termo = self.Termo.create({
            "paciente_id": self.paciente.id, "descricao": "Teste"})
        if "gz.sign.servico" in self.env:
            self.skipTest("gz_sign instalado nesta base")
        with self.assertRaises(UserError):
            termo.action_gz_assinar()
