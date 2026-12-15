# -*- coding: utf-8 -*-
"""API REST v1 — contrato, status HTTP e isolamento entre pacientes.

O que estes testes protegem é sobretudo o que a API **recusa**.

Endpoint público que atende paciente é superfície de ataque: cada falha
vira acesso a prontuário. O teste mais importante daqui é o que tenta
ler a consulta de outro paciente trocando o id na URL — a falha mais
comum em API REST e a mais fácil de explorar.

Status HTTP de verdade
----------------------
A versão anterior (JSON-RPC) devolvia 200 com ``ok:false`` para tudo.
Quem escreve app espera 401, 404, 409, 429 — sem isso o cliente precisa
inspecionar o corpo para saber se deu certo, e trata erro como sucesso
na primeira distração.
"""
import json
import pathlib

from odoo import fields
from odoo.tests import HttpCase, tagged


# `gz_up_a2` (upgrade clínico, 12/10/2026): a tarefa A2 reescreveu o portão
# `autenticado` (idempotência no savepoint da operação) e roda esta classe.
@tagged("post_install", "-at_install", "gz_api", "gz_upgrade", "gz_up_a2")
class TestApiV1(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Configuração fixada: com a grade semanal ligada na base, o
        # agendamento do teste de idempotência era recusado e o teste
        # passava sem conferir nada (o `if r1.status_code == 201`).
        cls.env.company.gz_validar_agenda_profissional = False
        cls.nascimento = fields.Date.to_date("1985-03-15")
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente API", "is_paciente": True,
            "vat": "529.982.247-25", "data_nascimento": cls.nascimento,
            "phone": "48999990000",
        })
        cls.outro = cls.env["res.partner"].create({
            "name": "Outro Paciente", "is_paciente": True,
            "vat": "111.444.777-35",
            "data_nascimento": fields.Date.to_date("1990-05-20"),
            "phone": "48999990001",
        })
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. API", "is_profissional_saude": True})
        # tipo_consulta_id é required=True no modelo. A fixture não o
        # passava e os dois testes de ISOLAMENTO — os mais importantes
        # daqui — morriam antes de chegar à verificação.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) \
            or cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Consulta API"})
        # SEM cr.commit() aqui.
        #
        # A primeira versão commitava, achando que a requisição HTTP
        # precisaria dos dados persistidos para enxergá-los. O Odoo
        # proíbe e tem razão:
        #
        #   AssertionError: Cannot commit or rollback a cursor from
        #   inside a test, this will lead to a broken cursor
        #
        # O HttpCase chama registry_enter_test_mode: o servidor de teste
        # usa o MESMO cursor da transação do teste, então tudo que foi
        # criado aqui já é visível. E commitar deixaria os dados na base
        # depois da suíte, sujando o ambiente a cada execução.

    def _token(self, paciente=None, cpf="52998224725", nasc=None):
        Acesso = self.env["gz.clinica.paciente.acesso"].sudo()
        Acesso.gz_solicitar_codigo(cpf, nasc or self.nascimento)
        acesso = Acesso.search(
            [("paciente_id", "=", (paciente or self.paciente).id)], limit=1)
        return Acesso.gz_validar_codigo(
            cpf, nasc or self.nascimento, acesso.codigo)["token"]

    def _get(self, caminho, token=None):
        cab = {"Authorization": "Bearer %s" % token} if token else {}
        return self.url_open("/api/v1/clinica" + caminho, headers=cab)

    def _post(self, caminho, dados=None, token=None):
        cab = {"Content-Type": "application/json"}
        if token:
            cab["Authorization"] = "Bearer %s" % token
        return self.url_open("/api/v1/clinica" + caminho,
                             data=json.dumps(dados or {}), headers=cab)

    # ── Descoberta ────────────────────────────────────────────────────

    def test_indice_publico(self):
        """Desenvolvedor de app abre a raiz primeiro. Sem isto recebe
        404 e conclui que o servidor está errado."""
        r = self._get("")
        self.assertEqual(r.status_code, 200)
        self.assertIn("openapi", r.json())

    def test_openapi_valido(self):
        """A especificação é o que permite gerar o cliente
        automaticamente."""
        r = self._get("/openapi.json")
        self.assertEqual(r.status_code, 200)
        espec = r.json()
        self.assertEqual(espec["openapi"][:3], "3.0")
        self.assertIn("/consultas", espec["paths"])
        self.assertIn("bearerAuth", espec["components"]["securitySchemes"])

    # ── Autenticação ──────────────────────────────────────────────────

    def test_sem_token_recusa_com_401(self):
        """401 e não 200 com erro no corpo: o app precisa saber pelo
        status, não inspecionando o texto."""
        self.assertEqual(self._get("/perfil").status_code, 401)

    def test_token_invalido_recusa(self):
        self.assertEqual(self._get("/perfil", "inventado").status_code, 401)

    def test_solicitar_devolve_202(self):
        r = self._post("/acesso/solicitar",
                       {"cpf": "52998224725",
                        "data_nascimento": str(self.nascimento)})
        self.assertEqual(r.status_code, 202)

    def test_resposta_neutra_para_cpf_inexistente(self):
        """Diferenciar transformaria o endpoint num verificador de
        cadastro — e quem é paciente da clínica é dado de saúde."""
        existente = self._post("/acesso/solicitar",
                               {"cpf": "52998224725",
                                "data_nascimento": str(self.nascimento)})
        fantasma = self._post("/acesso/solicitar",
                              {"cpf": "39053344705",
                               "data_nascimento": "1980-01-01"})
        self.assertEqual(existente.status_code, fantasma.status_code)
        self.assertEqual(existente.json(), fantasma.json())

    def test_codigo_invalido_devolve_401(self):
        r = self._post("/acesso/validar",
                       {"cpf": "52998224725",
                        "data_nascimento": str(self.nascimento),
                        "codigo": "000000"})
        self.assertEqual(r.status_code, 401)

    # ── A especificação não pode divergir das rotas ───────────────────

    def test_openapi_cobre_todas_as_rotas(self):
        """Especificação escrita à mão diverge — este teste impede.

        Documentação que mente é pior que documentação ausente: o
        desenvolvedor do app gera o cliente pela spec, e o endpoint que
        falta ali simplesmente não existe para ele.
        """
        import re
        from odoo.modules.module import get_module_path
        fonte = pathlib.Path(
            get_module_path("gz_clinica")) / "controllers" / "api_v1.py"
        rotas = set()
        for m in re.finditer(r'"(/api/v1/clinica[^"]*)"',
                             fonte.read_text(encoding="utf-8")):
            caminho = m.group(1).replace("/api/v1/clinica", "") or "/"
            # normaliza <int:consulta_id> → {consulta_id}
            caminho = re.sub(r"<[a-z]+:([a-z_]+)>", r"{\1}", caminho)
            rotas.add(caminho)

        espec = set(self._get("/openapi.json").json()["paths"])
        # Fora da comparação:
        #   /                → índice, não é operação
        #   /openapi.json    → a própria especificação
        #   /{qualquer}      → catch-all de rota inexistente; documentá-lo
        #                      sugeriria que existe um endpoint chamado
        #                      "qualquer", que é o oposto do propósito
        faltando = rotas - espec - {"/", "/openapi.json", "/{qualquer}"}
        self.assertFalse(
            faltando,
            "rotas fora da especificação OpenAPI: %s" % sorted(faltando))

    def test_paginacao_no_historico(self):
        """Sem paginação o app não mostra além das 50 primeiras — e um
        paciente antigo tem centenas de consultas."""
        r = self._get("/consultas?futuras=0&limite=5", self._token())
        self.assertEqual(r.status_code, 200)
        corpo = r.json()
        self.assertIn("paginacao", corpo)
        self.assertIn("tem_mais", corpo["paginacao"])

    def test_token_por_query_string_nao_autentica(self):
        """Query string vaza para log de acesso, histórico do navegador,
        cabeçalho Referer e log de proxy. Um token de 180 dias nesses
        quatro lugares é o mesmo que publicá-lo."""
        token = self._token()
        r = self.url_open("/api/v1/clinica/perfil?token=%s" % token)
        self.assertEqual(r.status_code, 401)

    # ── Sessões por dispositivo ───────────────────────────────────────

    def test_banco_guarda_hash_e_nao_o_token(self):
        """Um dump vazado do banco não pode entregar tokens usáveis.

        O claro vai para o app UMA vez; o banco fica com o SHA-256
        (64 hex). Se este teste falhar com token de 43 caracteres, a
        criação voltou a gravar o claro — e o dump volta a valer uma
        conta de paciente.

        A ideia veio de analisar módulos REST de terceiros que guardam
        a chave em claro: o defeito era visível lá e existia aqui.
        """
        claro = self._token()
        sessao = self.env["gz.clinica.paciente.sessao"].sudo().search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        self.assertNotEqual(sessao.token, claro,
                            "o banco está guardando o token em claro")
        self.assertEqual(len(sessao.token), 64,
                         "o gravado deveria ser SHA-256 em hex")
        # E o claro continua autenticando — o portão faz o hash:
        r = self._get("/perfil", token=claro)
        self.assertEqual(r.status_code, 200)

    def test_dispositivos_tem_tokens_diferentes(self):
        """Token único por paciente quebrava na troca de celular: o
        aparelho vendido continuava com acesso, e entrar no tablet
        deslogava o telefone."""
        t1 = self._token()
        t2 = self._token()
        self.assertNotEqual(t1, t2)
        # ambos continuam valendo
        self.assertEqual(self._get("/perfil", t1).status_code, 200)
        self.assertEqual(self._get("/perfil", t2).status_code, 200)

    def test_encerrar_uma_sessao_nao_derruba_a_outra(self):
        """Revogar tudo por um aparelho perdido obrigaria o paciente a
        refazer o acesso em todos — atrito no pior momento."""
        t1 = self._token()
        t2 = self._token()
        sessoes = self._get("/sessoes", t1).json()["sessoes"]
        alvo = next(s for s in sessoes if not s["atual"])
        r = self.url_open("/api/v1/clinica/sessoes/%s" % alvo["id"],
                          method="DELETE",
                          headers={"Authorization": "Bearer %s" % t1})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._get("/perfil", t1).status_code, 200)

    def test_sessao_de_outro_paciente_recusa(self):
        outro_token = self._token(self.outro, "11144477735",
                                  fields.Date.to_date("1990-05-20"))
        sessao_alheia = self._get("/sessoes", outro_token).json()["sessoes"][0]
        r = self.url_open(
            "/api/v1/clinica/sessoes/%s" % sessao_alheia["id"],
            method="DELETE",
            headers={"Authorization": "Bearer %s" % self._token()})
        self.assertEqual(r.status_code, 404)

    # ── Auditoria ─────────────────────────────────────────────────────

    def test_acesso_fica_registrado(self):
        """A LGPD trata dado de saúde como sensível e exige saber quem
        acessou o quê. Sem registro, token vazado não deixa rastro."""
        antes = self.env["gz.clinica.api.auditoria"].sudo().search_count([])
        self._get("/documentos", self._token())
        depois = self.env["gz.clinica.api.auditoria"].sudo().search_count([])
        self.assertGreater(depois, antes)

    def test_auditoria_registra_recusa(self):
        """Tentativa recusada é justamente o que interessa numa
        investigação."""
        token = self._token()
        self._get("/horarios", token)          # 400: sem profissional
        registro = self.env["gz.clinica.api.auditoria"].sudo().search(
            [("endpoint", "like", "horarios")], order="id desc", limit=1)
        self.assertTrue(registro)
        self.assertEqual(registro.status, 400)

    # ── Idempotência ──────────────────────────────────────────────────

    def test_repeticao_nao_duplica_agendamento(self):
        """Rede oscila, o app não recebe resposta e tenta de novo. Sem
        a chave, viram duas consultas no mesmo horário."""
        token = self._token()
        quando = fields.Datetime.to_string(
            fields.Datetime.add(fields.Datetime.now(), days=3))
        cab = {"Content-Type": "application/json",
               "Authorization": "Bearer %s" % token,
               "Idempotency-Key": "teste-uuid-123"}
        dados = json.dumps({"profissional_id": self.medico.id,
                            "data_hora": quando})
        r1 = self.url_open("/api/v1/clinica/consultas", data=dados,
                           headers=cab)
        r2 = self.url_open("/api/v1/clinica/consultas", data=dados,
                           headers=cab)
        self.assertEqual(r1.status_code, 201, r1.text)
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r1.json()["consulta"]["id"],
                         r2.json()["consulta"]["id"],
                         "a repetição criou uma SEGUNDA consulta")
        self.assertEqual(
            self.env["gz.clinica.consulta"].search_count(
                [("paciente_id", "=", self.paciente.id)]), 1)

    def test_chave_reutilizada_em_outro_endpoint_recusa(self):
        """Devolver a resposta do outro endpoint seria pior que
        recusar."""
        Idem = self.env["gz.clinica.api.idempotencia"].sudo()
        Idem.gz_gravar("chave-x", self.paciente, "/api/v1/clinica/consultas",
                       {"ok": True}, 201)
        r = Idem.gz_buscar("chave-x", self.paciente, "/outro/endpoint")
        self.assertTrue(r and r.get("conflito"))

    def test_chave_e_por_paciente(self):
        """Se fosse global, colisão de UUID entregaria a resposta de um
        paciente a outro — vazamento de dado de saúde."""
        Idem = self.env["gz.clinica.api.idempotencia"].sudo()
        Idem.gz_gravar("mesma-chave", self.paciente,
                       "/api/v1/clinica/consultas", {"a": 1}, 201)
        self.assertIsNone(Idem.gz_buscar(
            "mesma-chave", self.outro, "/api/v1/clinica/consultas"))

    # ── Nunca devolver HTML ───────────────────────────────────────────

    def test_rota_inexistente_devolve_json(self):
        """Sem catch-all, o Odoo entrega PÁGINA HTML de 404 — e o app
        que errou o caminho quebra no parser com mensagem inútil."""
        r = self._get("/endpoint-que-nao-existe")
        self.assertEqual(r.status_code, 404)
        self.assertIn("application/json", r.headers.get("Content-Type", ""))
        self.assertEqual(r.json()["erro"], "rota_inexistente")

    def test_corpo_malformado_devolve_json(self):
        """JSON quebrado no corpo não pode virar HTML de erro."""
        r = self.url_open(
            "/api/v1/clinica/acesso/solicitar",
            data="{isso não é json",
            headers={"Content-Type": "application/json"})
        self.assertIn("application/json", r.headers.get("Content-Type", ""))

    def test_rota_publica_sempre_json(self):
        for caminho in ("", "/openapi.json"):
            r = self._get(caminho)
            self.assertIn("application/json",
                          r.headers.get("Content-Type", ""),
                          "%s devolveu não-JSON" % caminho)

    # ── Isolamento entre pacientes ────────────────────────────────────

    def test_nao_le_consulta_de_outro_paciente(self):
        """O teste mais importante: trocar o id na URL não pode dar
        acesso ao atendimento de terceiro."""
        alheia = self.env["gz.clinica.consulta"].sudo().create({
            "paciente_id": self.outro.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=2),
            "tipo_consulta_id": self.tipo.id,
        })
        r = self._post("/consultas/%s/cancelar" % alheia.id,
                       {"motivo": "teste"}, self._token())
        self.assertEqual(r.status_code, 404,
                         "consulta de outro paciente ficou acessível")

    def test_consultas_traz_apenas_as_proprias(self):
        self.env["gz.clinica.consulta"].sudo().create({
            "paciente_id": self.outro.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=2),
            "tipo_consulta_id": self.tipo.id,
        })
        r = self._get("/consultas", self._token())
        self.assertEqual(r.status_code, 200)
        for c in r.json()["consultas"]:
            consulta = self.env["gz.clinica.consulta"].sudo().browse(c["id"])
            self.assertEqual(consulta.paciente_id, self.paciente)

    # ── Contrato ──────────────────────────────────────────────────────

    def test_perfil_traz_convenios(self):
        r = self._get("/perfil", self._token())
        self.assertEqual(r.status_code, 200)
        self.assertIn("convenios", r.json())

    def test_horarios_sem_profissional_devolve_400(self):
        """400 e não 409: o pedido está malformado, não em conflito."""
        r = self._get("/horarios", self._token())
        self.assertEqual(r.status_code, 400)

    def test_documentos_traz_as_tres_secoes(self):
        r = self._get("/documentos", self._token())
        self.assertEqual(r.status_code, 200)
        for secao in ("receitas", "atestados", "exames"):
            self.assertIn(secao, r.json())

    def test_retornos_disponivel(self):
        """Faltava no app: o médico marca 'volta em 30 dias' e a
        informação sumia depois do aviso por WhatsApp."""
        r = self._get("/retornos", self._token())
        self.assertEqual(r.status_code, 200)
        self.assertIn("retornos", r.json())

    def test_consulta_inexistente_devolve_404(self):
        r = self._post("/consultas/999999/reagendar",
                       {"data_hora": "2026-12-01 14:00:00"}, self._token())
        self.assertEqual(r.status_code, 404)

    def test_erro_traz_codigo_estavel(self):
        """O app decide pelo código, não pelo texto — que muda com
        tradução e revisão."""
        corpo = self._get("/perfil").json()
        self.assertIn("erro", corpo)
        self.assertEqual(corpo["erro"], "token_invalido")
