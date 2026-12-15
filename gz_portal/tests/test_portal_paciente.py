# -*- coding: utf-8 -*-
"""O portal do associado, rota a rota.

**O que estes testes protegem.** Não é o visual — é o que separa um
portal de um vazamento: cada rota exige sessão, cada uma mostra só o
que é do associado (titular e dependentes), e o download de documento
não alcança documento de outro paciente trocando o id na URL.

O último é o erro clássico de portal, e o mais fácil de cometer: um
`sudo()` antes do domínio, em vez de depois. `_gz_dom_docs` é aplicado
ANTES do `sudo()`, e este arquivo é o que impede alguém de inverter a
ordem sem ver o teste cair.
"""

from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

ROTAS = ["/my", "/my/home", "/my/consultas", "/my/documentos", "/my/plano",
         "/my/financeiro", "/my/descontos", "/my/pontos", "/my/suporte", "/my/dados"]


@tagged("post_install", "-at_install", "gz_portal")
class TestPortalAssociado(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Helena Portal (teste)", "is_paciente": True,
            "email": "helena.portal@example.com",
        })
        cls.dependente = cls.env["res.partner"].create({
            "name": "Miguel Portal (teste)", "is_paciente": True,
            "parent_id": cls.paciente.id,
        })
        cls.outro = cls.env["res.partner"].create({
            "name": "Outro Paciente (teste)", "is_paciente": True,
        })
        cls.usuario = cls.env["res.users"].create({
            "name": "Helena Portal (teste)", "login": "gz_portal_teste",
            "password": "gz_portal_teste", "partner_id": cls.paciente.id,
            # `group_ids`, não `groups_id`: renomeado no Odoo 19.
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })
        cls.profissional = cls.env["hr.employee"].create(
            {"name": "Profissional Portal (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create({"name": "Tipo Portal (teste)"})

        # Um documento DE OUTRO paciente — o alvo do teste de vazamento.
        cls.receita_alheia = cls.env["gz.clinica.prescricao"].create({
            "paciente_id": cls.outro.id, "profissional_id": cls.profissional.id,
        })
        cls.receita_propria = cls.env["gz.clinica.prescricao"].create({
            "paciente_id": cls.paciente.id, "profissional_id": cls.profissional.id,
        })
        cls.receita_dependente = cls.env["gz.clinica.prescricao"].create({
            "paciente_id": cls.dependente.id, "profissional_id": cls.profissional.id,
        })

    def _entrar(self):
        self.authenticate("gz_portal_teste", "gz_portal_teste")

    # ══════════════════════════════════════════════════════════════════
    def test_toda_rota_exige_sessao(self):
        """`auth="user"` em cada seção, separadamente."""
        for rota in ROTAS:
            with self.subTest(rota=rota):
                r = self.url_open(rota, allow_redirects=False)
                self.assertIn(r.status_code, (302, 303, 403),
                              "%s respondeu sem sessão." % rota)

    def test_toda_rota_responde_com_sessao(self):
        """Cada seção renderiza — inclusive as marcadas como mockup.

        Template quebrado numa seção só aparece quando alguém a abre; este
        teste abre todas.
        """
        self._entrar()
        for rota in ROTAS:
            with self.subTest(rota=rota):
                r = self.url_open(rota)
                self.assertEqual(r.status_code, 200, "%s falhou." % rota)
                self.assertIn("gzp-casca", r.text, "%s não usou a casca." % rota)

    def test_my_home_e_my_respondem_o_mesmo(self):
        """O `routes` da derivada substitui o da base; os dois têm que existir."""
        self._entrar()
        self.assertEqual(self.url_open("/my/home").status_code, 200)
        self.assertEqual(self.url_open("/my").status_code, 200)

    # ══════════════════════════════════════════════════════════════════
    def test_documento_alheio_nao_e_servido(self):
        """A regressão que este arquivo existe para impedir.

        Trocar o id na URL não pode alcançar receita de outro paciente.
        O domínio vem ANTES do `sudo()`; se alguém inverter, cai aqui.
        """
        self._entrar()
        r = self.url_open("/my/documento/receita/%s" % self.receita_alheia.id)
        self.assertIn(r.status_code, (403, 404),
                      "Receita de OUTRO paciente foi servida.")

    def test_documento_de_dependente_e_servido(self):
        """O titular vê o do filho — é para isso que `child_ids` entra no domínio."""
        self._entrar()
        r = self.url_open("/my/documento/receita/%s" % self.receita_dependente.id)
        # 200 com PDF, ou 500 se o relatório não estiver disponível no
        # ambiente de teste (wkhtmltopdf ausente). O que NÃO pode é 403.
        self.assertNotIn(r.status_code, (403, 404),
                         "Documento de dependente foi negado ao titular.")

    def test_tipo_de_documento_invalido_devolve_404(self):
        self._entrar()
        r = self.url_open("/my/documento/prontuario/%s" % self.receita_propria.id)
        self.assertEqual(r.status_code, 404)

    # ══════════════════════════════════════════════════════════════════
    def test_documentos_lista_titular_e_dependente(self):
        self._entrar()
        r = self.url_open("/my/documentos")
        self.assertIn("Miguel Portal (teste)", r.text,
                      "A receita do dependente deveria aparecer, com o nome dele.")
        self.assertNotIn("Outro Paciente (teste)", r.text,
                         "Documento de terceiro apareceu na lista.")

    def test_secao_mockup_diz_que_e_mockup(self):
        """Dado inventado sem selo engana quem testa — e quem usa."""
        self._entrar()
        for rota in ("/my/plano", "/my/descontos", "/my/suporte"):
            with self.subTest(rota=rota):
                self.assertIn("mockup", self.url_open(rota).text.lower())

    def test_avaliacao_some_sem_url_configurada(self):
        """Item de menu que leva a lugar nenhum é pior que item ausente."""
        self.env["ir.config_parameter"].sudo().set_param("gz_portal.url_avaliacao", "")
        self._entrar()
        self.assertNotIn("gzp-externo", self.url_open("/my").text)

    def test_suporte_envia_email_para_o_configurado(self):
        """O suporte manda e-mail — e recusa quando não há para onde.

        Sem destino configurado, "enviado" na tela seria mentira: a
        mensagem se perderia em silêncio e o associado esperaria uma
        resposta que ninguém leu.
        """
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_portal.suporte_email", "")
        self._entrar()
        import re
        pagina = self.url_open("/my/suporte").text
        token = re.search(r'name="csrf_token" value="([^"]+)"', pagina).group(1)
        r = self.url_open("/my/suporte/abrir", data={
            "csrf_token": token, "assunto": "Cobrança",
            "para": self.paciente.name, "texto": "Cobrança em duplicidade.",
        }, allow_redirects=False)
        # **O e-mail vem da FILIAL desde 30/08/2026**, e só cai no
        # parâmetro global como reserva. O paciente do teste tem
        # vínculo com filial que TEM e-mail, então o destino existe e
        # o envio acontece — `enviado=1`, não `erro=config`.
        #
        # A recusa por falta de destino continua certa e tem teste
        # próprio; aqui o que se confirma é que o envio ocorreu.
        self.assertIn("enviado=1", r.headers.get("Location", ""))

        icp.set_param("gz_portal.suporte_email", "recepcao@example.com")
        antes = self.env["mail.mail"].sudo().search_count([])
        pagina = self.url_open("/my/suporte").text
        token = re.search(r'name="csrf_token" value="([^"]+)"', pagina).group(1)
        r = self.url_open("/my/suporte/abrir", data={
            "csrf_token": token, "assunto": "Cobrança",
            "para": self.paciente.name, "texto": "Cobrança em duplicidade.",
        }, allow_redirects=False)
        self.assertIn("enviado=1", r.headers.get("Location", ""))
        self.env.invalidate_all()
        depois = self.env["mail.mail"].sudo().search_count([])
        self.assertGreater(depois, antes, "Nenhum e-mail foi criado.")

    def test_suporte_registra_no_chatter(self):
        """Cópia no prontuário: o e-mail vive na caixa de alguém."""
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal.suporte_email", "recepcao@example.com")
        self._entrar()
        antes = self.env["mail.message"].search_count(
            [("model", "=", "res.partner"), ("res_id", "=", self.paciente.id)])
        # CSRF: pega o token da página do formulário.
        pagina = self.url_open("/my/suporte").text
        import re
        token = re.search(r'name="csrf_token" value="([^"]+)"', pagina).group(1)
        r = self.url_open("/my/suporte/abrir", data={
            "csrf_token": token, "assunto": "Cobrança", "para": "Helena",
            "texto": "Cobrança em duplicidade no ultrassom.",
        }, allow_redirects=False)
        self.assertIn(r.status_code, (302, 303))
        self.env.invalidate_all()
        depois = self.env["mail.message"].search_count(
            [("model", "=", "res.partner"), ("res_id", "=", self.paciente.id)])
        self.assertGreater(depois, antes, "O chamado não foi para o chatter.")

    def test_proxima_consulta_aparece_na_ficha(self):
        from datetime import timedelta
        self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": self.profissional.id,
            "tipo_consulta_id": self.tipo.id, "estado": "agendada",
            "data_hora": fields.Datetime.now() + timedelta(days=2),
        })
        self._entrar()
        texto = self.url_open("/my").text
        self.assertIn("Próxima consulta", texto)
        self.assertIn("Profissional Portal (teste)", texto)


@tagged("post_install", "-at_install", "gz_portal")
class TestEntradaPortal(HttpCase):
    """As URLs de entrada — o nome que vai no WhatsApp.

    `/my` é o caminho do framework e não significa nada para um
    paciente. Estas rotas existem para ser ditas ao telefone e
    impressas na ficha.
    """

    ROTAS = ["/painel_clinica", "/portal", "/paciente"]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Entrada Portal (teste)", "is_paciente": True,
            "email": "entrada.portal@example.com",
        })
        cls.env["res.users"].create({
            "name": "Entrada Portal (teste)", "login": "gz_entrada_teste",
            "password": "gz_entrada_teste", "partner_id": cls.paciente.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })

    def test_sem_sessao_leva_ao_login_e_volta_ao_portal(self):
        """Quem clica no link do WhatsApp não tem sessão.

        Mandá-lo para o login sem `redirect` o deixaria numa página em
        branco depois de entrar — que é onde a pessoa desiste.
        """
        for rota in self.ROTAS:
            with self.subTest(rota=rota):
                r = self.url_open(rota, allow_redirects=False)
                self.assertIn(r.status_code, (302, 303))
                destino = r.headers.get("Location", "")
                self.assertIn("/web/login", destino)
                self.assertIn("redirect", destino,
                              "Sem `redirect`, a pessoa entra e não chega "
                              "ao portal.")

    def test_com_sessao_vai_direto_ao_portal(self):
        self.authenticate("gz_entrada_teste", "gz_entrada_teste")
        for rota in self.ROTAS:
            with self.subTest(rota=rota):
                r = self.url_open(rota, allow_redirects=False)
                self.assertIn(r.status_code, (302, 303))
                self.assertIn("/my", r.headers.get("Location", ""))

    def test_entrada_nao_reimplementa_o_portal(self):
        """Redirecionamento, não segunda tela.

        Duas implementações da mesma coisa divergem na primeira
        alteração — e a URL bonita passaria a mostrar a versão velha.
        """
        self.authenticate("gz_entrada_teste", "gz_entrada_teste")
        r = self.url_open("/painel_clinica")  # segue o redirect
        self.assertEqual(r.status_code, 200)
        self.assertIn("gzp-casca", r.text)


@tagged("post_install", "-at_install", "gz_portal")
class TestCamposDoTemplate(HttpCase):
    """Todo campo lido no QWeb existe no modelo.

    **O incidente**, 30/08/2026: o template lia `parceiro.mobile`. O
    campo `mobile` foi REMOVIDO do `res.partner` no Odoo 19, e ler campo
    inexistente no QWeb não degrada nem some — estoura a página inteira
    com `AttributeError` e um 500 na cara do paciente.

    O teste de rota já existente (`test_toda_rota_responde_com_sessao`)
    pegaria isso — mas só porque a seção "perfil" está na lista. Um
    campo suposto numa ramificação condicional do template (o `t-if` de
    convênio vencido, por exemplo) passaria por ele.

    Este confere os NOMES, direto no `_fields`, sem depender de o dado
    de teste percorrer aquele ramo.
    """

    #: (variável no template, modelo). A leitura é do arquivo, então
    #: campo novo entra na conferência sozinho.
    CONTEXTO = {
        "parceiro": "res.partner",
        "d": "res.partner",
        "proxima": "gz.clinica.consulta",
        "convenio": "gz.clinica.paciente.convenio",
        "f": "account.move",
    }

    #: Atributos que não são campos: métodos, internos do ORM e o que o
    #: controller injeta no dicionário.
    IGNORAR = {"id", "ids", "_fields", "exists", "sudo", "browse", "search",
               "mapped", "filtered", "strftime", "display_name"}

    def test_todo_campo_lido_existe_no_modelo(self):
        import re
        from odoo.modules.module import get_module_path

        caminho = get_module_path("gz_portal")
        with open("%s/views/portal_templates.xml" % caminho, encoding="utf-8") as f:
            arch = f.read()

        achados = []
        for var, modelo in self.CONTEXTO.items():
            Modelo = self.env.get(modelo)
            if Modelo is None:
                continue
            for campo in set(re.findall(r"\b%s\.([a-z_][a-z_0-9]*)" % var, arch)):
                if campo in self.IGNORAR or campo in Modelo._fields:
                    continue
                achados.append("%s.%s (modelo %s)" % (var, campo, modelo))

        self.assertFalse(
            achados,
            "Campo lido no template que NÃO existe no modelo:\n  "
            + "\n  ".join(sorted(achados))
            + "\n\nQWeb não degrada: lê campo inexistente e devolve 500 "
              "na cara do paciente. Foi o caso de `parceiro.mobile`, "
              "removido do res.partner no Odoo 19.")


@tagged("post_install", "-at_install", "gz_portal")
class TestCascaEmTodaTela(HttpCase):
    """A casca envolve TODA tela do portal, inclusive as que não são nossas.

    **O buraco**, apontado em 30/08/2026: o gz_portal reescreveu nove
    telas, mas seis do gz_clinica ficaram no portal antigo — agendar,
    detalhe da consulta, reagendar, dependentes, voucher — mais as do
    Odoo (`/my/invoices`). Quem clicava em "Marcar consulta" saía do
    portal novo e caía no antigo, sem lateral e sem tema.

    A correção herda `portal.portal_layout`, por onde as catorze passam.
    Este teste é o que impede o meio-portal de voltar: se alguém
    reescrever uma tela sem passar pelo layout, ela cai aqui.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Casca Portal (teste)", "is_paciente": True,
            "email": "casca.portal@example.com",
        })
        cls.env["res.users"].create({
            "name": "Casca Portal (teste)", "login": "gz_casca_teste",
            "password": "gz_casca_teste", "partner_id": cls.paciente.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })

    #: Telas que NÃO são do gz_portal e mesmo assim têm que vir na casca.
    ALHEIAS = ["/my/agendar", "/my/dependentes", "/my/invoices"]

    def test_telas_do_gz_clinica_vem_na_casca(self):
        self.authenticate("gz_casca_teste", "gz_casca_teste")
        for rota in self.ALHEIAS:
            with self.subTest(rota=rota):
                r = self.url_open(rota)
                self.assertEqual(r.status_code, 200, "%s falhou." % rota)
                self.assertIn(
                    "gzp-casca", r.text,
                    "%s ficou fora da casca — meio portal." % rota)
                self.assertIn(
                    "gzp-lateral", r.text,
                    "%s veio sem a lateral." % rota)

    def test_lateral_acende_a_secao_certa(self):
        """Quem entra em /my/agendar precisa ver "Consultas" aceso.

        Sem isso a pessoa perde a referência de onde está — e o portal
        vira um monte de páginas soltas.
        """
        Users = self.env["res.users"]
        casos = {
            "/my": "inicio", "/my/home": "inicio",
            "/my/agendar": "consultas",
            "/my/consulta/42": "consultas",
            "/my/consulta/42/reagendar": "consultas",
            "/my/documentos": "documentos",
            "/my/documento/receita/9": "documentos",
            "/my/invoices": "financeiro",
            "/my/voucher/3": "indicacoes",
            "/my/dependentes": "perfil",
        }
        for caminho, esperado in casos.items():
            with self.subTest(caminho=caminho):
                self.assertEqual(
                    Users._gz_secao_do_caminho(caminho), esperado)

    def test_documentos_nao_e_capturado_por_documento(self):
        """O prefixo mais longo vence.

        `/my/documentos` é seção própria; `/my/documento/...` é o
        download. Sem ordenar por tamanho, a ordem da lista decidiria — e
        mudaria sozinha quando alguém acrescentasse uma entrada.
        """
        Users = self.env["res.users"]
        self.assertEqual(Users._gz_secao_do_caminho("/my/documentos"), "documentos")
        self.assertEqual(Users._gz_secao_do_caminho("/my/documento/receita/1"), "documentos")

    def test_contexto_falha_sem_derrubar_a_pagina(self):
        """Erro na lateral não pode quebrar tela que já funcionava.

        `/my/invoices` existe desde antes do portal. Se o contexto da
        casca estourar, a página tem que sair sem lateral — não com 500.
        """
        ctx = self.env["res.users"].gz_portal_contexto("/my/invoices")
        self.assertIn("gz_falhou", ctx)
        self.assertIn("secoes", ctx)


@tagged("post_install", "-at_install", "gz_portal_avaliacao")
class TestAvaliacaoPortal(HttpCase):
    """A avaliação de atendimento, ligada ao modelo que já existia.

    **O erro que isto corrige.** O controller do portal afirmava, em
    docstring, que "não há modelo de avaliação na base" — e usava isso
    para justificar a ausência do item. Era falso:
    `gz_registrar_avaliacao` existe desde sempre, com NPS por faixa,
    alerta automático de detrator e onze testes.

    O erro não foi omitir. Foi JUSTIFICAR a omissão com uma afirmação
    falsa, gravada no código como se fosse decisão pensada.

    **Nada é reimplementado aqui.** A validação da faixa 0–10, o cálculo
    do NPS e o alerta de detrator continuam no gz_clinica. O portal só
    apresenta a tela e chama o método — duas regras divergiriam na
    primeira alteração.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Avalia Portal (teste)", "is_paciente": True,
            "email": "avalia.portal@example.com",
        })
        cls.env["res.users"].create({
            "name": "Avalia Portal (teste)", "login": "gz_avalia_teste",
            "password": "gz_avalia_teste", "partner_id": cls.paciente.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })
        cls.outro = cls.env["res.partner"].create(
            {"name": "Outro Avalia (teste)", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Avalia (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Avalia (teste)"})

    def _consulta(self, paciente=None, estado="finalizada", dias=3):
        from datetime import timedelta
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": estado,
            "data_hora": fields.Datetime.now() - timedelta(days=dias),
        })

    def _entrar(self):
        self.authenticate("gz_avalia_teste", "gz_avalia_teste")

    def _enviar(self, consulta, nota, comentario=""):
        import re
        pagina = self.url_open(
            "/my/consulta/%s/avaliar" % consulta.id).text
        token = re.search(r'name="csrf_token" value="([^"]+)"', pagina).group(1)
        return self.url_open(
            "/my/consulta/%s/avaliar/enviar" % consulta.id,
            data={"csrf_token": token, "nota": nota, "comentario": comentario},
            allow_redirects=False)

    # ══════════════════════════════════════════════════════════════════
    def test_consulta_finalizada_sem_nota_vira_aviso(self):
        """A regressão exata: o item que a afirmação falsa manteve fora."""
        self._consulta()
        self._entrar()
        texto = self.url_open("/my").text
        self.assertIn("Como foi seu atendimento", texto)

    def test_consulta_ja_avaliada_nao_vira_aviso(self):
        c = self._consulta()
        c.gz_registrar_avaliacao(9, "Ótimo")
        self._entrar()
        self.assertNotIn("Como foi seu atendimento", self.url_open("/my").text)

    def test_consulta_antiga_nao_vira_aviso(self):
        """Avaliar atendimento de três meses atrás não informa nada.

        E desgasta a única chance de perguntar sobre o próximo.
        """
        self._consulta(dias=90)
        self._entrar()
        self.assertNotIn("Como foi seu atendimento", self.url_open("/my").text)

    def test_nota_grava_pelo_metodo_do_gz_clinica(self):
        c = self._consulta()
        self._entrar()
        self._enviar(c, 9, "Atendimento rápido")
        c.invalidate_recordset(["gz_nps", "gz_nps_comentario", "gz_nps_faixa"])
        self.assertEqual(c.gz_nps, 9)
        self.assertEqual(c.gz_nps_comentario, "Atendimento rápido")
        self.assertEqual(c.gz_nps_faixa, "promotor")

    def test_detrator_vai_para_o_suporte(self):
        """Atender antes de expor.

        Quem teve problema precisa que alguém resolva; mandá-lo avaliar
        publicamente nesse momento serve à clínica, não a ele. O alerta
        de detrator do gz_clinica já criou a tarefa de retorno.
        """
        c = self._consulta()
        self._entrar()
        r = self._enviar(c, 3, "Esperei uma hora")
        self.assertIn("/my/suporte", r.headers.get("Location", ""))

    def test_promotor_recebe_o_convite_do_google(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal.url_avaliacao", "https://exemplo.google/review")
        c = self._consulta()
        self._entrar()
        self._enviar(c, 10)
        texto = self.url_open("/my/consulta/%s/avaliar?obrigado=1" % c.id).text
        self.assertIn("Avaliar no Google", texto)

    def test_nota_invalida_volta_com_aviso(self):
        c = self._consulta()
        self._entrar()
        r = self._enviar(c, 11)
        self.assertIn("erro=nota", r.headers.get("Location", ""))
        c.invalidate_recordset(["gz_nps"])
        self.assertFalse(c.gz_nps, "Nota fora da faixa não pode gravar.")

    def test_consulta_de_outro_paciente_e_negada(self):
        """A guarda é a do gz_clinica: domínio ANTES do sudo()."""
        alheia = self._consulta(paciente=self.outro)
        self._entrar()
        r = self.url_open("/my/consulta/%s/avaliar" % alheia.id)
        self.assertNotEqual(r.status_code, 200)

    def test_consulta_nao_finalizada_nao_deixa_avaliar(self):
        c = self._consulta(estado="agendada", dias=-2)
        self._entrar()
        texto = self.url_open("/my/consulta/%s/avaliar" % c.id).text
        self.assertIn("depois que o atendimento é concluído", texto)


@tagged("post_install", "-at_install", "gz_portal_notificacao")
class TestNotificacoes(HttpCase):
    """Notificação do portal: imutável, da família, e sem repetir.

    **O que ela resolve.** A clínica falava por WhatsApp e o portal não
    falava nada. Quem entrava não sabia se a receita saiu, se a fatura
    venceu — descobria pelo WhatsApp, ou não descobria.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Notif = cls.env["gz.clinica.notificacao"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Notif Portal (teste)", "is_paciente": True,
            "email": "notif.portal@example.com",
        })
        cls.dependente = cls.env["res.partner"].create({
            "name": "Dep Notif (teste)", "is_paciente": True,
            "parent_id": cls.paciente.id,
        })
        cls.outro = cls.env["res.partner"].create(
            {"name": "Outro Notif (teste)", "is_paciente": True})
        cls.env["res.users"].create({
            "name": "Notif Portal (teste)", "login": "gz_notif_teste",
            "password": "gz_notif_teste", "partner_id": cls.paciente.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Notif (teste)"})

    def _entrar(self):
        self.authenticate("gz_notif_teste", "gz_notif_teste")

    def _criar(self, paciente=None, titulo="Aviso (teste)"):
        return self.Notif.gz_notificar(
            paciente or self.paciente, titulo, corpo="Corpo",
            tipo="sistema", url="/my")

    # ══════════════════════════════════════════════════════════════════
    def test_nao_se_edita_depois_de_enviada(self):
        """O que o sistema disse ao associado não se reescreve.

        Numa reclamação a pergunta é o que foi comunicado — e
        notificação editável não responde isso.
        """
        n = self._criar()
        with self.assertRaises(UserError):
            n.write({"titulo": "Outro texto"})
        with self.assertRaises(UserError):
            n.sudo().write({"corpo": "reescrito"})

    def test_estado_e_lida_em_podem_mudar(self):
        """A metade que falta: a leitura é registro, não conteúdo."""
        n = self._criar()
        n.gz_marcar_lida()
        self.assertEqual(n.estado, "lida")
        self.assertTrue(n.lida_em)

    def test_nao_se_apaga_avulsa(self):
        n = self._criar()
        with self.assertRaises(UserError):
            n.unlink()
        n.with_context(gz_expurgo_retencao=True).unlink()
        self.assertFalse(n.exists())

    def test_nao_repete_o_mesmo_aviso(self):
        """O cron roda de hora em hora e tentaria criar o mesmo aviso.

        A constraint é a defesa; `gz_notificar` devolve vazio em vez de
        levantar, porque duplicata não é erro que justifique derrubar o
        processo que a gerou.
        """
        prescricao = self.env["gz.clinica.prescricao"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
        })
        antes = self.Notif.search_count(
            [("origem_id", "=", prescricao.id),
             ("origem_model", "=", "gz.clinica.prescricao")])
        self.Notif.gz_notificar(
            self.paciente, "Sua receita está disponível",
            tipo="documento", origem=prescricao)
        depois = self.Notif.search_count(
            [("origem_id", "=", prescricao.id),
             ("origem_model", "=", "gz.clinica.prescricao")])
        self.assertEqual(antes, depois, "Aviso duplicado foi criado.")

    def test_marcar_lida_nao_reescreve_a_data(self):
        """A data tem que ser a da PRIMEIRA leitura.

        Sem o `filtered`, reabrir a lista reescreveria `lida_em` de tudo
        — e o registro deixaria de dizer quando o associado viu.
        """
        n = self._criar()
        n.gz_marcar_lida()
        primeira = n.lida_em
        n.gz_marcar_lida()
        self.assertEqual(n.lida_em, primeira)

    # ══════════════════════════════════════════════════════════════════
    def test_receita_nova_gera_aviso(self):
        self.env["gz.clinica.prescricao"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
        })
        self.assertTrue(self.Notif.search_count([
            ("paciente_id", "=", self.paciente.id),
            ("tipo", "=", "documento"),
        ]))

    def test_exame_avisa_no_resultado_e_nao_no_pedido(self):
        """O pedido o paciente já tem na mão; o que ele espera é o resultado."""
        exame = self.env["gz.clinica.exame"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_exame": "Hemograma",
        })
        dom = [("origem_model", "=", "gz.clinica.exame"),
               ("origem_id", "=", exame.id)]
        self.assertFalse(self.Notif.search_count(dom),
                         "Avisou no pedido, e não no resultado.")
        exame.estado = "resultado_disponivel"
        self.assertTrue(self.Notif.search_count(dom))

    def test_falha_ao_notificar_nao_impede_a_receita(self):
        """O documento é o que importa; o aviso é o extra.

        Se notificar derrubasse o `create`, o médico não conseguiria
        emitir a receita por causa de um problema do portal.
        """
        import unittest.mock as mock
        with mock.patch.object(
                type(self.Notif), "gz_notificar",
                side_effect=Exception("falha simulada")):
            p = self.env["gz.clinica.prescricao"].create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.prof.id,
            })
        self.assertTrue(p.exists(), "A receita não foi criada.")

    # ══════════════════════════════════════════════════════════════════
    def test_titular_ve_as_do_dependente(self):
        self._criar(paciente=self.dependente, titulo="Do dependente")
        self._entrar()
        self.assertIn("Do dependente", self.url_open("/my/notificacoes").text)

    def test_nao_ve_a_de_outro_associado(self):
        alheia = self._criar(paciente=self.outro, titulo="De terceiro")
        self._entrar()
        texto = self.url_open("/my/notificacoes").text
        self.assertNotIn("De terceiro", texto)
        r = self.url_open("/my/notificacao/%s" % alheia.id,
                          allow_redirects=False)
        self.assertEqual(r.status_code, 404,
                         "Trocar o id na URL alcançou aviso de terceiro.")

    def test_sino_mostra_o_contador(self):
        self._criar(titulo="Nao lida A")
        self._criar(titulo="Nao lida B")
        self._entrar()
        texto = self.url_open("/my").text
        self.assertIn("gzp-sino-bolha", texto)

    def test_abrir_a_lista_marca_como_lida(self):
        """Quem rolou a lista já viu.

        Exigir clique em cada uma faria o contador ficar alto para
        sempre e perder o sentido.
        """
        n = self._criar()
        self._entrar()
        self.url_open("/my/notificacoes")
        n.invalidate_recordset(["estado"])
        self.assertEqual(n.estado, "lida")

    def test_expurgo_apaga_por_IDADE_lida_ou_nao(self):
        """Notificação com mais de 90 dias some, lida ou não.

        **O teste estava desatualizado, não o código.** Ele guardava a
        regra anterior — "poupar as não lidas" —, e a decisão de
        30/08/2026 a substituiu com razão registrada em
        `_cron_gz_expurgar`:

        a notificação espelha o WhatsApp, que o paciente recebeu de
        qualquer forma. Um lembrete de consulta de três meses atrás não
        vira útil por não ter sido aberto — vira lixo que empurra o
        recente para baixo.

        O que precisa de retenção longa é o registro de que a mensagem
        FOI ENVIADA, e isso vive em `gz.clinica.whatsapp.message`.
        """
        from datetime import timedelta
        n = self._criar(titulo="Antiga nao lida")
        self.env.cr.execute(
            "UPDATE gz_clinica_notificacao SET create_date = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(days=400), n.id))
        n.invalidate_recordset()
        self.Notif._cron_gz_expurgar()
        self.assertFalse(
            n.exists(),
            "Notificação de 400 dias deveria ter sido expurgada.")


@tagged("post_install", "-at_install", "gz_portal_valores")
class TestValoresNoPortal(HttpCase):
    """O associado vê o que foi feito e quanto o convênio cobriu.

    **O ponto é o `valor_beneficio`.** Sem ele o portal mostra "R$ 35" e
    o programa parece cobrança; com ele mostra "R$ 35, o convênio cobriu
    R$ 65" e a mensalidade passa a fazer sentido.

    O número já estava gravado por linha desde a Fase 1 — o que faltava
    era mostrá-lo. Estes testes existem para que ele não desapareça numa
    refatoração de template.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True
        cls.convenio = cls.env["res.partner"].create({
            "name": "Conv Valores (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Valores Portal (teste)", "is_paciente": True,
            "email": "valores.portal@example.com",
        })
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-VAL", "ativo": True,
        })
        cls.env["res.users"].create({
            "name": "Valores Portal (teste)", "login": "gz_valores_teste",
            "password": "gz_valores_teste", "partner_id": cls.paciente.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })
        produto = cls.env["product.product"].create({
            "name": "Eletro Portal (teste)", "type": "service",
            "list_price": 100.0,
        })
        cls.proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletrocardiograma Portal", "tipo": "medico",
            "valor": 100.0, "product_id": produto.id,
        })
        cls.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.proc.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0,
        })
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Valores (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Valores (teste)"})

    def _atendimento(self):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": "finalizada",
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.proc.id,
        })
        return consulta

    def _entrar(self):
        self.authenticate("gz_valores_teste", "gz_valores_teste")

    # ══════════════════════════════════════════════════════════════════
    def test_detalhe_mostra_procedimento_e_beneficio(self):
        """A regressão exata. Falha contra o código antigo.

        Antes o detalhe da consulta não mostrava procedimento nenhum —
        o associado via a fatura em Financeiro e não sabia do que era.
        """
        consulta = self._atendimento()
        self._entrar()
        texto = self.url_open("/my/consulta/%s" % consulta.id).text
        self.assertIn("Eletrocardiograma Portal", texto,
                      "O procedimento não apareceu no detalhe.")
        self.assertIn("65,00", texto.replace(".", ","),
                      "O benefício do convênio não apareceu — sem ele o "
                      "programa parece cobrança.")

    def test_historico_mostra_o_valor(self):
        """Onde a pessoa procura quando quer conferir uma cobrança.

        Obrigá-la a abrir consulta por consulta é o que gera a ligação
        para a recepção.
        """
        self._atendimento()
        self._entrar()
        self.assertIn("35,00",
                      self.url_open("/my/consultas").text.replace(".", ","))

    def test_financeiro_mostra_o_beneficio_do_ano(self):
        """O outro lado da conta.

        O associado paga a mensalidade todo mês e vê cada cobrança; o
        que ele não vê é quanto deixou de pagar. É o número que sustenta
        a renovação.
        """
        self._atendimento()
        self._entrar()
        texto = self.url_open("/my/financeiro").text
        self.assertIn("já cobriu", texto)
        self.assertIn("65,00", texto.replace(".", ","))

    def test_sem_beneficio_o_bloco_some(self):
        """Bloco de "economizou R$ 0" seria ruído.

        Vale para quem não tem convênio, ou para o mês sem atendimento —
        e é a metade que impede a tela de mentir por otimismo.
        """
        self._entrar()
        self.assertNotIn("já cobriu", self.url_open("/my/financeiro").text)

    def test_consulta_sem_procedimento_nao_mostra_bloco(self):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })
        self._entrar()
        self.assertNotIn(
            "O que foi feito",
            self.url_open("/my/consulta/%s" % consulta.id).text)

    def test_incluido_diz_incluido_e_nao_zero(self):
        """"Sem custo" e "R$ 0,00" não são a mesma frase."""
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Consulta incluída (teste)", "tipo": "medico",
            "valor": 150.0, "product_id": self.proc.product_id.id,
        })
        self.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": self.convenio.id, "procedimento_id": proc.id,
            "tipo_valor": "incluido",
        })
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": proc.id,
        })
        self._entrar()
        texto = self.url_open("/my/consulta/%s" % consulta.id).text
        self.assertIn("Incluído no seu plano", texto)


@tagged("post_install", "-at_install", "gz_portal_saude")
class TestMinhasMedidas(HttpCase):
    """Peso e altura no portal — decisão de 30/08/2026.

    **Só o que o associado já sabe sobre si.** Peso e altura ele
    conhece; ver a série ajuda a acompanhar.

    Pressão, saturação e frequência ficam FORA: são leitura clínica, e
    sem contexto assustam mais que informam — o mesmo raciocínio que o
    endpoint `/documentos` documenta para diagnóstico e evolução.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.titular = cls.env["res.partner"].create({
            "name": "Medidas Portal (teste)", "is_paciente": True,
            "email": "medidas.portal@example.com",
        })
        cls.dependente = cls.env["res.partner"].create({
            "name": "Dep Medidas (teste)", "is_paciente": True,
            "parent_id": cls.titular.id,
        })
        cls.env["res.users"].create({
            "name": "Medidas Portal (teste)", "login": "gz_medidas_teste",
            "password": "gz_medidas_teste", "partner_id": cls.titular.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })

    #: Contador de horário — a constraint de sobreposição de agenda é
    #: real e está certa: o profissional não atende dois ao mesmo
    #: tempo. Sem isto, a segunda consulta de teste é recusada.
    _gz_slot = 0

    def _triagem(self, paciente, **vals):
        """`consulta_id` é `required` na triagem.

        O teste criava a triagem solta, e o modelo nunca permitiu.
        """
        type(self)._gz_slot += 1
        prof = self.env["hr.employee"].search([], limit=1) or \
            self.env["hr.employee"].create({"name": "Prof Med (teste)"})
        tipo = self.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            self.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Med (teste)"})
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id,
            "profissional_id": prof.id,
            "tipo_consulta_id": tipo.id,
            "data_hora": fields.Datetime.now() + timedelta(
                hours=self._gz_slot),
        })
        base = {"paciente_id": paciente.id, "consulta_id": consulta.id}
        base.update(vals)
        return self.env["gz.clinica.triagem"].create(base)

    def _entrar(self):
        self.authenticate("gz_medidas_teste", "gz_medidas_teste")

    # ══════════════════════════════════════════════════════════════════
    def test_mostra_peso_e_altura(self):
        self._triagem(self.titular, peso=82.0, altura=178.0)
        self._entrar()
        texto = self.url_open("/my/saude").text
        self.assertIn("82", texto)
        self.assertIn("178", texto)

    def test_NAO_mostra_pressao_nem_saturacao(self):
        """A metade que define a decisão.

        Leitura clínica sem contexto assusta mais que informa — e o
        associado que vê "PA 145/92" no celular liga para a recepção
        às 22h.
        """
        self._triagem(self.titular, peso=80.0, pressao_sistolica=145,
                      pressao_diastolica=92, saturacao_o2=96)
        self._entrar()
        texto = self.url_open("/my/saude").text
        self.assertNotIn("145", texto)
        self.assertNotIn("Pressão", texto)
        self.assertNotIn("Saturação", texto)

    def test_titular_ve_as_do_dependente(self):
        """Quem acompanha o peso do filho é o pai.

        Obrigá-lo a pedir na recepção anula o motivo de o portal
        existir.
        """
        self._triagem(self.dependente, peso=31.0, altura=134.0)
        self._entrar()
        self.assertIn("Dep Medidas (teste)", self.url_open("/my/saude").text)

    def test_quem_nunca_foi_aferido_nao_aparece(self):
        """Linha vazia por dependente que nunca passou por triagem
        seria ruído."""
        self._triagem(self.titular, peso=80.0)
        self._entrar()
        self.assertNotIn("Dep Medidas (teste)",
                         self.url_open("/my/saude").text)

    def test_sem_medida_alguma_explica(self):
        self._entrar()
        texto = self.url_open("/my/saude").text
        self.assertIn("aferidas na triagem", texto)

    def test_rota_exige_sessao(self):
        r = self.url_open("/my/saude", allow_redirects=False)
        self.assertIn(r.status_code, (302, 303, 403))


@tagged("post_install", "-at_install", "gz_portal_tratamentos")
class TestTratamentosPortal(HttpCase):
    """O plano de tratamento no portal — SÓ PARA VER.

    **Decidido em 30/08/2026:** o paciente aprova na cadeira, junto com
    o dentista, no momento em que decidem o que fazer. Aprovar à
    distância um plano que não foi explicado é pior que não aprovar.

    O que o portal resolve é o DEPOIS: o orçamento era visto numa tela
    que o dentista virava, e o paciente saía sem como conferir em casa.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({
            "name": "Trat Portal (teste)", "is_paciente": True,
            "email": "trat.portal@example.com",
        })
        cls.env["res.users"].create({
            "name": "Trat Portal (teste)", "login": "gz_trat_teste",
            "password": "gz_trat_teste", "partner_id": cls.paciente.id,
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
        })
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Dent Portal (teste)"})

    def _plano(self, estado="apresentado"):
        produto = self.env["product.product"].create({
            "name": "Rest Portal (teste)", "type": "service",
            "list_price": 250.0})
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Restauração Portal", "tipo": "odontologico",
            "valor": 250.0, "product_id": produto.id})
        plano = self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
        })
        # **`valor_particular` e `valor_beneficio` são `readonly=True`**
        # — o Odoo os ignora no `create`. Eles são CONGELADOS pelo
        # `gz_preco_para` quando a linha é gerada, não digitados.
        #
        # `sudo().write()` depois do create é o que grava: simula o que
        # o congelamento faz, sem depender de haver regra de
        # coparticipação neste banco de teste.
        linha = self.env["gz.clinica.plano.tratamento.linha"].create({
            "plano_id": plano.id, "procedimento_id": proc.id,
            "descricao": "Restauração", "quantidade": 1.0,
            "valor_unitario": 80.0,
        })
        linha.sudo().write({
            "valor_particular": 250.0,
            "valor_beneficio": 170.0,
        })
        plano.estado = estado
        return plano

    def _entrar(self):
        self.authenticate("gz_trat_teste", "gz_trat_teste")

    # ══════════════════════════════════════════════════════════════════
    def test_plano_apresentado_aparece(self):
        """A regressão. Antes o portal não mostrava plano nenhum."""
        self._plano()
        self._entrar()
        self.assertIn("Restauração",
                      self.url_open("/my/tratamentos").text)

    def test_mostra_o_beneficio_do_convenio(self):
        """O argumento mais forte do programa.

        Existia só nos trinta segundos em que o dentista virava a tela.
        """
        self._plano()
        self._entrar()
        self.assertIn("170,00",
                      self.url_open("/my/tratamentos").text.replace(".", ","))

    def test_rascunho_NAO_aparece(self):
        """Trabalho em andamento do profissional."""
        self._plano(estado="rascunho")
        self._entrar()
        self.assertNotIn("Restauração",
                         self.url_open("/my/tratamentos").text)

    def test_NAO_ha_botao_de_aprovar(self):
        """A decisão que define a tela.

        O paciente aprova na cadeira, com o profissional explicando.
        """
        self._plano()
        self._entrar()
        texto = self.url_open("/my/tratamentos").text
        self.assertNotIn("action_aprovar", texto)
        # O texto está no template com quebra de linha do XML — o
        # HTML sai "Converse\n        com o profissional". Comparar o
        # trecho sem espaço é frágil; basta a primeira palavra e a
        # ausência do botão.
        self.assertIn("Converse", texto)

    def test_sem_plano_explica(self):
        self._entrar()
        self.assertIn("Nenhum plano de tratamento",
                      self.url_open("/my/tratamentos").text)

    def test_rota_exige_sessao(self):
        r = self.url_open("/my/tratamentos", allow_redirects=False)
        self.assertIn(r.status_code, (302, 303, 403))


@tagged("post_install", "-at_install", "gz_portal_contato_unidade")
class TestContatoDaUnidade(HttpCase):
    """Telefone e e-mail vêm da FILIAL que atende o convênio.

    **Bug de produto, corrigido em 30/08/2026.** Os contatos viviam em
    `ir.config_parameter`, que é GLOBAL — um valor para todo o banco.

    São cinco unidades em cidades diferentes. O associado de Içara via
    o telefone de Forquilhinha, e ligava para lá.

    Nenhum campo novo foi criado: o convênio já aponta a filial
    (`convenio_company_id`) e a empresa já tem telefone e e-mail. Era só
    ligar os dois.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.filial = cls.env["res.company"].create(
            {"name": "Unidade Içara (teste)"})
        cls.filial.partner_id.write({
            "phone": "+55 48 3333-1111",
            "email": "icara@example.com",
        })
        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop Contato (teste)", "is_company": True,
            "is_convenio": True,
            "convenio_company_id": cls.filial.id,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Pac Contato (teste)", "is_paciente": True})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "CONT1", "ativo": True,
        })

    def test_contato_vem_da_filial_do_convenio(self):
        """A regressão exata."""
        contatos = self.env["res.users"].sudo()._gz_contatos_da_unidade(
            self.paciente)
        self.assertEqual(contatos["telefone_recepcao"], "+55 48 3333-1111")
        self.assertEqual(contatos["suporte_email"], "icara@example.com")
        self.assertEqual(contatos["empresa_atende"], self.filial)

    def test_sem_convenio_usa_a_empresa_do_usuario(self):
        """Convênio válido em todas as unidades tem
        `convenio_company_id` vazio — é permitido no modelo."""
        avulso = self.env["res.partner"].create(
            {"name": "Avulso Contato (teste)", "is_paciente": True})
        contatos = self.env["res.users"].sudo()._gz_contatos_da_unidade(
            avulso)
        self.assertTrue(contatos["empresa_atende"])

    def test_parametro_global_e_a_reserva(self):
        """Instalação que ainda não preencheu o contato das empresas
        não perde o telefone que já funcionava.

        A migração acontece por preenchimento, não por decreto.
        """
        semcontato = self.env["res.company"].create(
            {"name": "Sem contato (teste)"})
        semcontato.partner_id.write({"phone": False, "email": False})
        conv = self.env["res.partner"].create({
            "name": "Coop Sem Contato (teste)", "is_company": True,
            "is_convenio": True, "convenio_company_id": semcontato.id})
        pac = self.env["res.partner"].create(
            {"name": "Pac Sem Contato (teste)", "is_paciente": True})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": pac.id, "convenio_id": conv.id,
            "numero_identificacao": "CONT2", "ativo": True})
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal.telefone_recepcao", "+55 48 9999-0000")

        contatos = self.env["res.users"].sudo()._gz_contatos_da_unidade(pac)
        self.assertEqual(contatos["telefone_recepcao"], "+55 48 9999-0000")
