# -*- coding: utf-8 -*-
"""O chatter clínico é log de auditoria — não se edita.

O defeito encontrado em uso: na ficha do paciente havia um ícone de
lápis, e dava para reescrever "Triagem concluída — PA: 150/130 | SpO2:
50%" trocando o valor para 100%.

A triagem original permanecia intacta — o dado clínico não era alterado
—, mas o chatter passava a contar outra história. Divergência entre o
registro e o log do registro.

A regra nativa do Odoo permite isso: ``_check_can_update_message_content``
recusa mensagem com rastreamento de campo e mensagem que não seja
comentário. As nossas são comentários comuns.

O que importa aqui
------------------
Log de auditoria que pode ser reescrito não é log de auditoria. Se a
informação está errada, a correção é uma mensagem NOVA — é assim que
prontuário funciona no papel, e a razão é a mesma.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_chatter")
class TestChatterImutavel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Chatter", "is_paciente": True})
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Chatter", "is_profissional_saude": True})

    # ── A marcação ────────────────────────────────────────────────────

    def test_mensagem_de_modelo_clinico_e_marcada(self):
        from odoo import fields
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=1),
        })
        msg = consulta.message_post(body="Registro de atendimento")
        self.assertTrue(msg.gz_clinico)

    def test_mensagem_na_ficha_com_contexto_e_marcada(self):
        """O caso que foi editado: a mensagem nasce em res.partner, não
        num modelo clínico, e a lista de MODELOS_CLINICOS não a alcança.
        O contexto explícito na chamada é o que a marca."""
        msg = self.paciente.with_context(
            gz_registro_clinico=True).message_post(
                body="Triagem concluída — PA 150/130 | SpO2 50%")
        self.assertTrue(msg.gz_clinico)

    def test_recado_comum_nao_e_marcado(self):
        """Recado que a recepção escreve na ficha continua editável —
        não é registro de atendimento."""
        msg = self.paciente.message_post(body="Paciente pediu para ligar")
        self.assertFalse(msg.gz_clinico)

    # ── O bloqueio ────────────────────────────────────────────────────

    def test_nao_edita_mensagem_clinica(self):
        msg = self.paciente.with_context(
            gz_registro_clinico=True).message_post(
                body="Triagem concluída — SpO2 50%")
        with self.assertRaises(UserError):
            self.paciente._check_can_update_message_content(msg)

    def test_edita_recado_comum(self):
        """A restrição vale só para registro de atendimento. Bloquear
        tudo tiraria uma função legítima do chatter.

        `message_type="comment"` explícito: o default do `message_post`
        mudou e a mensagem passou a nascer como `notification`, que o
        `mail_thread` do Odoo recusa editar por conta própria — "Only
        messages type comment can have their content updated". O teste
        caía por uma restrição do framework, não pela nossa.
        """
        msg = self.paciente.message_post(
            body="Anotação", message_type="comment")
        # não levanta
        self.paciente._check_can_update_message_content(msg)

    def test_administrador_tambem_nao_edita(self):
        """**Não é restrição de papel — é propriedade do registro.**

        O administrador tem acesso a tudo por decisão de produto. Mas
        "acesso a tudo" e "reescrever histórico" são coisas
        diferentes: registro que alguém pode reescrever tem o mesmo
        valor probatório de registro nenhum.

        Ninguém edita nota clínica — nem quem escreveu. Corrige-se
        acrescentando, que é como prontuário de papel sempre
        funcionou.
        """
        msg = self.paciente.with_context(
            gz_registro_clinico=True).message_post(body="SpO2 50%")
        with self.assertRaises(UserError):
            self.paciente.sudo()._check_can_update_message_content(msg)

    def test_regra_nativa_continua_valendo(self):
        """Estende, não substitui: as recusas do Odoo — mensagem com
        rastreamento, tipo diferente de comentário — seguem ativas."""
        msg = self.paciente.message_post(
            body="Notificação", message_type="notification")
        with self.assertRaises(UserError):
            self.paciente._check_can_update_message_content(msg)

    # ── Sem duplicação de dado clínico ────────────────────────────────

    def test_ficha_do_paciente_nao_repete_sinais_vitais(self):
        """A ficha registra O QUE aconteceu, não os valores.

        A mensagem de triagem concluída trazia PA, temperatura, peso e
        SpO2. Isso duplicava o dado: o valor real vive na triagem, e a
        cópia no contato podia divergir — foi o que aconteceu quando
        alguém editou "SpO2: 50%" para "100%".

        Imutabilidade resolve metade: impede a edição, mas mantém a
        duplicação. E dado duplicado sempre acha um jeito de divergir —
        uma correção retroativa na triagem, por exemplo, que a mensagem
        antiga não acompanharia.
        """
        import re
        import pathlib
        from odoo.modules.module import get_module_path

        fonte = pathlib.Path(
            get_module_path("gz_clinica")) / "models" / "consulta_fluxo.py"
        texto = fonte.read_text(encoding="utf-8")
        # o trecho que montava as linhas de sinais vitais
        for termo in ("pressao_sistolica", "saturacao_o2", "temperatura"):
            for m in re.finditer(termo, texto):
                trecho = texto[max(0, m.start() - 300):m.start()]
                self.assertNotIn(
                    "_gz_registrar_no_paciente", trecho,
                    "sinal vital voltou para a mensagem da ficha (%s)" % termo)

    # ── Cobertura das chamadas ────────────────────────────────────────

    def test_todas_as_chamadas_na_ficha_usam_o_contexto(self):
        """Chamada nova, escrita por alguém que não conhece esta regra,
        deixaria a mensagem editável sem ninguém notar."""
        import re
        import pathlib
        from odoo.modules.module import get_module_path

        faltando = []
        for modulo in ("gz_clinica", "gz_addons"):
            caminho = get_module_path(modulo)
            if not caminho:
                continue
            for f in pathlib.Path(caminho).rglob("*.py"):
                if "__pycache__" in str(f) or "/tests/" in str(f):
                    continue
                texto = f.read_text(encoding="utf-8", errors="ignore")
                for m in re.finditer(r"\.paciente_id\.(\w+)", texto):
                    if m.group(1) == "message_post":
                        linha = texto[:m.start()].count("\n") + 1
                        faltando.append("%s:%s" % (f.name, linha))
        self.assertFalse(
            faltando,
            "message_post na ficha do paciente sem "
            "with_context(gz_registro_clinico=True): %s" % faltando)
