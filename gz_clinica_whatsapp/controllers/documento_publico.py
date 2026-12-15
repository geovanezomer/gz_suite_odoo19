# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Endpoint público com token expirável para servir PDFs de documentos
# clínicos (prescrição, atestado) via link no WhatsApp.
#
# Fluxo:
#   1. Regra de WhatsApp usa placeholder {link_documento}
#   2. Na renderização, o sistema gera um token único para o documento
#   3. O paciente recebe: "Seu documento está disponível: <url>"
#   4. O link funciona por 72h, sem necessidade de login
#
# LGPD: o token é único por documento, expira, e só serve o PDF —
# não dá acesso a nenhuma outra informação do sistema. O corpo da
# mensagem WhatsApp nunca contém o conteúdo clínico em si.

import hashlib
import hmac
import logging
from datetime import timedelta

from odoo import fields, http
from odoo.http import request, Response

_logger = logging.getLogger(__name__)

# Validade do token em horas
TOKEN_EXPIRY_HOURS = 72


class DocumentoPublicoController(http.Controller):

    @http.route(
        "/clinica/documento/<string:doc_type>/<int:doc_id>/<string:token>",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def serve_documento(self, doc_type, doc_id, token, **kwargs):
        """Serve o PDF de um documento clínico se o token for válido."""
        # Validar tipo de documento
        if doc_type not in ("prescricao", "atestado"):
            return Response("Documento não encontrado.", status=404)

        model_map = {
            "prescricao": {
                "model": "gz.clinica.prescricao",
                "report": "gz_clinica.action_report_receita_medica",
                "filename_prefix": "Receita",
            },
            "atestado": {
                "model": "gz.clinica.atestado",
                "report": "gz_clinica.action_report_atestado",
                "filename_prefix": "Atestado",
            },
        }
        config = model_map[doc_type]

        # Buscar documento
        env = request.env
        doc = env[config["model"]].sudo().browse(doc_id)
        if not doc.exists():
            return Response("Documento não encontrado.", status=404)

        # Validar token
        expected_token = self._generate_token(doc_type, doc_id, doc.create_date)
        # `compare_digest` e não `!=`: comparação comum vaza o número de
        # caracteres corretos pelo tempo de resposta, e sem rate limit
        # nesta rota isso é explorável.
        if not hmac.compare_digest(str(token), str(expected_token)):
            _logger.warning(
                "gz_clinica_whatsapp: token inválido para %s/%s",
                doc_type, doc_id,
            )
            return Response("Link inválido ou expirado.", status=403)

        # Verificar expiração
        if doc.create_date:
            expiry = doc.create_date + timedelta(hours=TOKEN_EXPIRY_HOURS)
            if fields.Datetime.now() > expiry:
                return Response(
                    "Este link expirou. Entre em contato com a clínica "
                    "para solicitar um novo acesso.",
                    status=410,  # Gone
                )

        # Gerar PDF
        try:
            report = env.ref(config["report"])
            pdf_content, _ = report.sudo()._render_qweb_pdf(
                report.id, [doc.id],
            )
        except Exception:  # noqa: BLE001
            _logger.exception(
                "gz_clinica_whatsapp: erro ao gerar PDF %s/%s",
                doc_type, doc_id,
            )
            return Response("Erro ao gerar documento.", status=500)

        paciente_nome = doc.paciente_id.name or "Paciente"
        filename = f"{config['filename_prefix']} - {paciente_nome} - {doc.name}.pdf"

        # RASTRO do download, no chatter do paciente.
        #
        # A rota entrega dado de saúde a quem tiver o link, e até aqui
        # não deixava registro nenhum: numa reclamação, a clínica não
        # conseguiria dizer se o documento foi baixado, quando, nem de
        # onde. A `ROTAS-PUBLICAS.md` pedia isto desde 06/08.
        #
        # No CHATTER e não em `gz.clinica.acesso.log`: aquele modelo
        # registra quem ABRIU o prontuário pelo sistema, e deriva o
        # papel do usuário logado — aqui não há usuário, e forçar o
        # encaixe gravaria "Usuário Público" com papel vazio, o que
        # sujaria a auditoria interna sem informar nada.
        #
        # Falha ao registrar NÃO derruba a entrega: o documento é do
        # paciente, e travar o acesso dele porque o rastro não gravou
        # inverte a hierarquia entre as duas coisas.
        try:
            ip = (request.httprequest.headers.get("X-Forwarded-For", "")
                  .split(",")[-1].strip()
                  or request.httprequest.remote_addr or "—")
            doc.paciente_id.sudo().with_context(
                gz_registro_clinico=True).message_post(body=(
                    "📄 %s baixado pelo link enviado por WhatsApp "
                    "(%s) — IP %s." % (
                        config["filename_prefix"], doc.name or "", ip)))
        except Exception:  # noqa: BLE001
            _logger.exception(
                "gz_clinica_whatsapp: falha ao registrar o download de "
                "%s/%s. O documento foi entregue mesmo assim.",
                doc_type, doc_id)

        return request.make_response(
            pdf_content,
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Disposition", f'inline; filename="{filename}"'),
                ("Cache-Control", "no-store, no-cache, must-revalidate"),
            ],
        )

    @staticmethod
    def _generate_token(doc_type, doc_id, create_date, env=None):
        """HMAC-SHA256 com o segredo da base.

        **O que havia antes, e por que não bastava.** O token era
        `sha256("gz_clinica_wa:{tipo}:{id}:{create_date}")[:32]` — um
        hash de dados INTEIRAMENTE ADIVINHÁVEIS. O tipo está na URL, o
        id é sequencial, e `create_date` tem resolução de segundo: com
        72 h de validade, são 259.200 candidatos, sem rate limit na
        rota. Quem soubesse a hora aproximada da consulta reduzia isso a
        alguns milhares.

        O que trafega aqui é receita e atestado — dado de saúde, art. 11
        da LGPD.

        `database.secret` é o segredo que toda base Odoo já tem, único
        por instalação e nunca exposto. Sem ele o hash volta a ser
        adivinhável, então a ausência levanta em vez de degradar em
        silêncio: link que não funciona é problema visível; link que
        funciona para qualquer um, não.

        O `create_date` permanece na composição por dois motivos: mantém
        o token estável dentro da validade (o mesmo link funciona
        enquanto vale) e invalida tudo se o documento for recriado.
        """
        # Também fora de uma requisição (rotina, teste): sem requisição o
        # `request` não está ligado e quebrava com "object is not bound".
        env = env if env is not None else request.env
        segredo = env["ir.config_parameter"].sudo().get_param(
            "database.secret")
        if not segredo:
            raise ValueError(
                "database.secret ausente — sem ele o token do documento "
                "clínico volta a ser adivinhável.")
        base = "gz_clinica_wa:%s:%s:%s" % (doc_type, doc_id, create_date)
        return hmac.new(segredo.encode(), base.encode(),
                        hashlib.sha256).hexdigest()[:32]

    @classmethod
    def generate_document_url(cls, doc_type, doc_id, create_date, base_url,
                              env=None):
        """Gera a URL completa para um documento. Chamado pelo render
        de placeholders no motor de regras — que roda em ROTINA, sem
        requisição web: sem o env, o link quebrava ali (26/09/2026)."""
        token = cls._generate_token(doc_type, doc_id, create_date, env=env)
        return f"{base_url}/clinica/documento/{doc_type}/{doc_id}/{token}"
