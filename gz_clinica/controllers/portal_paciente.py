# -*- coding: utf-8 -*-
"""Portal do paciente.

**Sobre "portal fino" — o mal-entendido que vale desfazer.**

Fino descreve **onde mora a regra**, não a aparência. Visualmente isto é
QWeb nativo do Odoo: herda `portal.portal_layout`, o tema do site, as
cores, as fontes. Editável pelo Website Builder como qualquer página.

O que "fino" significa é que os controllers **não calculam nada**. Eles
buscam, delegam ao modelo e renderizam:

```python
vagas = Consulta.gz_horarios_disponiveis(...)   # o mesmo método que o app chama
return request.render("gz_clinica.portal_agendar", {"vagas": vagas})
```

Se o portal implementasse a própria lógica de "quais horários estão
livres", passariam a existir duas versões da mesma regra — e elas
divergem. Alguém corrige a duração por tipo de consulta num lugar e
esquece do outro, e o paciente vê no site uma vaga que o app diz não
existir.

Portal e aplicativo viram **duas janelas para a mesma lógica**.

## Segurança

Toda rota é `auth="user"` e filtra por `partner_id` da sessão. Paciente
não vê agenda de outro nem prontuário de ninguém — o portal expõe
agendamento e pontos, não registro clínico.

`sudo()` aparece só depois de o vínculo com o parceiro da sessão estar
provado, e sempre com o domínio já restrito.

O `paciente_id` que chega do navegador (seletor "para quem") é conferido
no servidor contra a família da sessão (`_gz_portal_para_quem`, primitiva
`_gz_vinculos_familia`): id de terceiro é recusado com 403, não trocado em
silêncio pelo titular.

## Escrita com savepoint

Agendar, remarcar, cancelar e confirmar rodam dentro de
`request.env.cr.savepoint()`. A recusa do modelo (conflito, constraint)
pode vir DEPOIS do INSERT/UPDATE; sem o savepoint, o portal mostraria
"não foi possível" e a requisição terminaria com commit — gravando a
metade que já tinha ido para o banco.
"""
import logging
from datetime import date
from urllib.parse import urlencode

from odoo import _, fields, http
from odoo.exceptions import AccessError, UserError
from odoo.http import request
from odoo.addons.portal.controllers.portal import CustomerPortal

_logger = logging.getLogger(__name__)


class GzClinicaPortal(CustomerPortal):
    """Área do paciente.

    Herda `CustomerPortal` para ganhar o menu lateral, o breadcrumb e a
    contagem de itens que o Odoo já monta — em vez de reconstruir.
    """

    def _prepare_home_portal_values(self, counters):
        """Contadores no painel do portal.

        Só calcula o que foi pedido: o Odoo passa a lista dos contadores
        visíveis, e computar os outros seria trabalho jogado fora a cada
        abertura da página inicial.
        """
        valores = super()._prepare_home_portal_values(counters)
        parceiro = request.env.user.partner_id

        if "consulta_count" in counters:
            valores["consulta_count"] = request.env[
                "gz.clinica.consulta"].sudo().search_count(
                    self._gz_dominio_consultas(parceiro))
        if "pontos_saldo" in counters:
            valores["pontos_saldo"] = parceiro.gz_pontos_saldo
        return valores

    # ── Utilidades de escopo ─────────────────────────────────────────

    def _gz_parceiro(self):
        """Parceiro da sessão. Nunca vem de parâmetro."""
        return request.env.user.partner_id

    def _gz_dominio_consultas(self, parceiro):
        """Consultas do titular E de seus dependentes.

        O titular agenda para os filhos, e um portal que só mostrasse as
        dele obrigaria a ligar para a recepção — que é o custo que o
        portal deveria eliminar.

        a família (`gz_dependente_ids`, derivada do registro do convênio) é o vínculo do Odoo, que a clínica já usa
        para dependente.
        """
        ids = [parceiro.id] + parceiro.gz_dependente_ids.ids
        return [("paciente_id", "in", ids)]

    def _gz_consulta_do_paciente(self, consulta_id):
        """Busca a consulta garantindo que é dele.

        O `sudo()` vem DEPOIS do domínio restrito: sem isso, trocar o id
        na URL daria acesso à consulta de qualquer um. É o erro clássico
        de portal, e o mais fácil de cometer.
        """
        parceiro = self._gz_parceiro()
        consulta = request.env["gz.clinica.consulta"].sudo().search(
            self._gz_dominio_consultas(parceiro)
            + [("id", "=", int(consulta_id))], limit=1)
        if not consulta:
            raise AccessError(_("Consulta não encontrada."))
        return consulta

    @staticmethod
    def _gz_int(valor):
        """Inteiro positivo do parâmetro, ou 0 (texto torto não vira 500)."""
        texto = str(valor or "").strip()
        return int(texto) if texto.isdigit() else 0

    @staticmethod
    def _gz_data(valor):
        """`date` do parâmetro 'AAAA-MM-DD', ou None."""
        try:
            return date.fromisoformat(str(valor or "").strip()[:10])
        except ValueError:
            return None

    def _gz_paciente_escolhido(self, parceiro, paciente_id):
        """O paciente do seletor "para quem", provado no servidor.

        Sem `paciente_id`, é o próprio titular. Com ele, tem de ser da
        família da sessão (`_gz_portal_para_quem`): o id de um estranho —
        ou do dependente de outro titular — é recusado, não trocado pelo
        titular (agendar no nome errado era o defeito).
        """
        para_quem = parceiro._gz_portal_para_quem()
        if not paciente_id:
            return para_quem[:1]
        alvo = para_quem.filtered(
            lambda p: p.id == self._gz_int(paciente_id))
        if not alvo:
            raise AccessError(_(
                "Você só pode agendar para si ou para seus dependentes."))
        return alvo

    def _gz_unidades(self):
        """Profissionais que atendem pelo portal, agrupados por unidade.

        Profissional de saúde ativo com agenda semanal cadastrada (sem
        faixa, a grade é sempre vazia). As cinco filiais aparecem: o
        associado escolhe onde quer ser atendido. Devolve
        ``([{"nome", "profissionais"}], todos)``.
        """
        profissionais = request.env["hr.employee"].sudo().search(
            [("is_profissional_saude", "=", True),
             ("disponibilidade_ids", "!=", False)],
            order="company_id, name")
        unidades = []
        for empresa in profissionais.company_id:
            unidades.append({
                "nome": empresa.gz_agenda_nome_publico or empresa.name,
                "profissionais": profissionais.filtered(
                    lambda p, e=empresa: p.company_id == e),
            })
        unidades.sort(key=lambda u: u["nome"])
        return unidades, profissionais

    def _gz_vagas(self, profissional, dia, duracao_minutos=None):
        """``(vagas, motivo)`` da grade ÚNICA para o dia.

        A lista é a plana de `gz_horarios_disponiveis` (`inicio` em UTC
        para gravar, `hora_local` para mostrar). Vazia, o motivo
        estrutural vem de `_gz_motivo_sem_vaga` (dia que não abre); sem
        motivo, é agenda cheia — e o template diz isso.
        """
        if not profissional or not dia:
            return [], False
        Consulta = request.env["gz.clinica.consulta"].sudo()
        vagas = Consulta.gz_horarios_disponiveis(
            profissional.id, dia, duracao_minutos=duracao_minutos)
        motivo = False if vagas else Consulta._gz_motivo_sem_vaga(
            profissional, dia)
        return vagas, motivo

    # ── Minhas consultas ─────────────────────────────────────────────

    @http.route(["/my/consultas"], type="http", auth="user", website=True)
    def portal_consultas(self, **kw):
        parceiro = self._gz_parceiro()
        Consulta = request.env["gz.clinica.consulta"].sudo()
        dominio = self._gz_dominio_consultas(parceiro)
        agora = fields.Datetime.now()

        return request.render("gz_clinica.portal_consultas", {
            "proximas": Consulta.search(
                dominio + [("data_hora", ">=", agora),
                           ("estado", "in", ("agendada", "sala_espera"))],
                order="data_hora asc", limit=20),
            "anteriores": Consulta.search(
                dominio + [("data_hora", "<", agora)],
                order="data_hora desc", limit=20),
            "page_name": "consultas",
        })

    @http.route(["/my/consulta/<int:consulta_id>"], type="http",
                auth="user", website=True)
    def portal_consulta(self, consulta_id, **kw):
        consulta = self._gz_consulta_do_paciente(consulta_id)
        pode_cancelar, aviso_cancelar = consulta.gz_portal_pode_cancelar()
        return request.render("gz_clinica.portal_consulta_detalhe", {
            "consulta": consulta,
            "pode_cancelar": pode_cancelar,
            "aviso_cancelar": aviso_cancelar,
            "motivos": consulta.gz_portal_motivos_cancelamento(),
            "page_name": "consultas",
        })

    # ── Agendar ──────────────────────────────────────────────────────

    @http.route(["/my/agendar"], type="http", auth="user", website=True)
    def portal_agendar(self, profissional_id=None, data=None,
                       paciente_id=None, **kw):
        """Vagas livres.

        **Aqui está o "fino".** Nenhum cálculo: chama
        `gz_horarios_disponiveis`, o MESMO método que a API do
        aplicativo chama. Duração por tipo de consulta, higienização de
        sala, ausência do profissional — tudo já resolvido lá.

        Reimplementar aqui criaria a segunda versão da regra, e as duas
        divergiriam na primeira correção que alguém esquecesse de
        replicar.

        `paciente_id` (seletor "para quem"): o titular ou um dependente
        dele — conferido no servidor. O link "Agendar" da lista de
        dependentes já chega com o id.
        """
        # `is_profissional_saude` — nome conferido em
        # `models/hr_employee.py:17`. Escrevi
        # `gz_is_profissional_clinica` na primeira versão, com um
        # `getattr` de guarda: o campo não existe, a guarda mascarava, e
        # o portal listaria TODO funcionário da empresa como
        # profissional — inclusive a recepção e o financeiro.
        #
        # É o padrão que já custou três defeitos nesta base: `getattr`
        # com default não substitui conferir o nome.
        parceiro = self._gz_parceiro()
        paciente = self._gz_paciente_escolhido(parceiro, paciente_id)
        unidades, profissionais = self._gz_unidades()
        profissional = profissionais.filtered(
            lambda p: p.id == self._gz_int(profissional_id))
        dia = self._gz_data(data)
        vagas, motivo = self._gz_vagas(profissional, dia)
        return request.render("gz_clinica.portal_agendar", {
            "parceiro": parceiro,
            "para_quem": parceiro._gz_portal_para_quem(),
            "paciente": paciente,
            "unidades": unidades,
            "profissional": profissional,
            "profissional_id": profissional.id,
            "data": dia and dia.isoformat(),
            "data_rotulo": dia and dia.strftime("%d/%m/%Y"),
            "vagas": vagas,
            "motivo_sem_vaga": motivo,
            "page_name": "agendar",
        })

    @http.route(["/my/agendar/confirmar"], type="http", auth="user",
                website=True, methods=["POST"], csrf=True)
    def portal_agendar_confirmar(self, profissional_id=None, data_hora=None,
                                 paciente_id=None, **kw):
        """Cria a consulta.

        O paciente pode agendar para si ou para um dependente — e o
        `paciente_id` é conferido contra a família DELE, nunca aceito como
        veio (403). O horário tem de ser uma vaga da grade, e a regra toda
        mora em `gz_portal_agendar` (portal_autonomia.py).
        """
        parceiro = self._gz_parceiro()
        paciente = self._gz_paciente_escolhido(parceiro, paciente_id)
        profissional = request.env["hr.employee"].sudo().browse(
            self._gz_int(profissional_id)).exists()
        try:
            with request.env.cr.savepoint():
                consulta = request.env["gz.clinica.consulta"] \
                    .gz_portal_agendar(parceiro, paciente, profissional,
                                       data_hora)
        except UserError as exc:
            # A validação é do modelo — o portal não a duplica, só mostra
            # o que ela disse.
            return request.render("gz_clinica.portal_agendar_erro", {
                "erro": str(exc),
                "paciente": paciente,
                "page_name": "agendar",
            })
        return request.redirect("/my/consulta/%s" % consulta.id)

    @http.route(["/my/consulta/<int:consulta_id>/cancelar"], type="http",
                auth="user", website=True, methods=["POST"], csrf=True)
    def portal_cancelar(self, consulta_id, motivo=None, observacao=None,
                        **kw):
        """Cancelamento pelo paciente.

        A lista é a curta, na língua do paciente
        (`gz_portal_motivos_cancelamento`), e o CÓDIGO vai para
        `gz_cancelar` com canal portal — a mesma porta da recepção, que
        libera a vaga para a lista de espera.

        "Quero outra data" não cancela: leva à tela de remarcar. Quem quer
        outro dia não precisa perder a consulta para descobrir que havia
        vaga.
        """
        consulta = self._gz_consulta_do_paciente(consulta_id)
        if motivo == "remarcar":
            return request.redirect("/my/consulta/%s/reagendar" % consulta.id)
        try:
            with request.env.cr.savepoint():
                # A janela é do MODELO, não do controller: a mesma regra
                # vale para o app.
                consulta.gz_portal_cancelar(motivo, observacao)
        except UserError as exc:
            return request.render("gz_clinica.portal_consulta_bloqueio", {
                "consulta": consulta,
                "aviso": str(exc),
                "page_name": "consultas",
            })
        return request.redirect("/my/consultas")

    # ── Reagendar ────────────────────────────────────────────────────

    @http.route(["/my/consulta/<int:consulta_id>/reagendar"], type="http",
                auth="user", website=True)
    def portal_reagendar(self, consulta_id, data=None, **kw):
        """Vagas para remarcar.

        **É a rota que mais tira ligação da recepção** — "quero
        remarcar" é a segunda pergunta mais frequente, atrás só de "que
        horas é minha consulta".

        A grade é a do profissional da consulta, com a duração DELA.
        """
        consulta = self._gz_consulta_do_paciente(consulta_id)
        pode, aviso = consulta.gz_portal_pode_reagendar()
        if not pode:
            return request.render("gz_clinica.portal_consulta_bloqueio", {
                "consulta": consulta, "aviso": aviso,
                "page_name": "consultas",
            })

        dia = self._gz_data(data)
        vagas, motivo = self._gz_vagas(
            consulta.profissional_id, dia,
            duracao_minutos=consulta.duracao_minutos or None)
        return request.render("gz_clinica.portal_reagendar", {
            "consulta": consulta,
            "data": dia and dia.isoformat(),
            "data_rotulo": dia and dia.strftime("%d/%m/%Y"),
            "vagas": vagas,
            "motivo_sem_vaga": motivo,
            "page_name": "consultas",
        })

    @http.route(["/my/consulta/<int:consulta_id>/reagendar/confirmar"],
                type="http", auth="user", website=True,
                methods=["POST"], csrf=True)
    def portal_reagendar_confirmar(self, consulta_id, data_hora=None, **kw):
        consulta = self._gz_consulta_do_paciente(consulta_id)
        try:
            with request.env.cr.savepoint():
                agendada = consulta.gz_portal_reagendar(data_hora)
        except UserError as exc:
            return request.render("gz_clinica.portal_consulta_bloqueio", {
                "consulta": consulta, "aviso": str(exc),
                "page_name": "consultas",
            })
        return request.redirect("/my/consulta/%s" % agendada.id)

    @http.route(["/my/consulta/<int:consulta_id>/confirmar"], type="http",
                auth="user", website=True, methods=["POST"], csrf=True)
    def portal_confirmar_presenca(self, consulta_id, **kw):
        """Substitui a ligação de confirmação, que é a tarefa mais
        repetitiva do dia da recepção. Grava o selo único
        (`gz_marcar_confirmacao('confirmada', 'portal')`)."""
        consulta = self._gz_consulta_do_paciente(consulta_id)
        try:
            with request.env.cr.savepoint():
                consulta.gz_portal_confirmar_presenca()
        except UserError as exc:
            return request.render("gz_clinica.portal_consulta_bloqueio", {
                "consulta": consulta, "aviso": str(exc),
                "page_name": "consultas",
            })
        return request.redirect("/my/consulta/%s" % consulta_id)

    # ── Meus dados ───────────────────────────────────────────────────

    @http.route(["/my/dados"], type="http", auth="user", website=True)
    def portal_dados(self, **kw):
        parceiro = self._gz_parceiro()
        company = request.env.company
        Convenio = request.env["res.partner"].sudo()
        return request.render("gz_clinica.portal_dados", {
            "parceiro": parceiro,
            "convenios": Convenio.search(
                [("is_convenio", "=", True), ("is_company", "=", True)]),
            "meus_convenios": parceiro.convenio_ids,
            "solicitacoes": parceiro.gz_solicitacao_ids[:10],
            # Q11 (obra 0811): celular e e-mail só para leitura, com o texto do PRD §5 A6
            "texto_contato": parceiro._gz_portal_texto_contato(),
            "permite_editar": company.gz_portal_permite_editar_contato,
            "permite_foto": company.gz_portal_permite_foto,
            "permite_convenio": company.gz_portal_permite_convenio,
            "page_name": "dados",
        })

    @http.route(["/my/dados/salvar"], type="http", auth="user",
                website=True, methods=["POST"], csrf=True)
    def portal_dados_salvar(self, **kw):
        """Grava só o que a lista de permissão do modelo aceita.

        O controller não decide o que pode: quem decide é
        `gz_portal_atualizar`, e ele filtra por lista de PERMISSÃO —
        campo novo no `res.partner` entra como proibido por padrão.
        """
        parceiro = self._gz_parceiro()
        # SEM `mobile`: o campo não existe no `res.partner` do Odoo
        # 19, e aceitá-lo aqui levaria um `AttributeError` ao write.
        # SEM `phone` e `email` (Q11, obra 0811): o contato só muda na
        # recepção, pelo "Atualizar contato".
        valores = {campo: kw[campo] for campo in
                   ("street", "street2", "city", "zip")
                   if kw.get(campo) is not None}
        foto = kw.get("image_1920")
        if foto and hasattr(foto, "read"):
            import base64
            valores["image_1920"] = base64.b64encode(foto.read())
        try:
            parceiro.gz_portal_atualizar(valores)
        except UserError as exc:
            return request.redirect("/my/dados?erro=%s" % exc)
        return request.redirect("/my/dados?ok=1")

    @http.route(["/my/dados/convenio"], type="http", auth="user",
                website=True, methods=["POST"], csrf=True)
    def portal_convenio(self, convenio_id, numero_identificacao,
                        paciente_id=None, **kw):
        """Cria SOLICITAÇÃO, não altera o cadastro.

        Carteirinha errada vira glosa semanas depois, quando ninguém
        mais lembra de onde veio o número. A recepção já confere
        documento no atendimento — isto só dá a ela a lista.
        """
        parceiro = self._gz_parceiro()
        if not request.env.company.gz_portal_permite_convenio:
            return request.redirect("/my/dados")

        alvo = int(paciente_id) if paciente_id else parceiro.id
        if alvo not in [parceiro.id] + parceiro.gz_dependente_ids.ids:
            raise AccessError(_(
                "Você só pode alterar seus dados e os de seus "
                "dependentes."))

        request.env["gz.clinica.solicitacao.cadastro"].sudo().create({
            "paciente_id": alvo,
            "solicitante_id": parceiro.id,
            "tipo": "convenio",
            "convenio_id": int(convenio_id),
            "numero_identificacao": (numero_identificacao or "").strip(),
        })
        return request.redirect("/my/dados?solicitado=1")

    # ── Dependentes ──────────────────────────────────────────────────

    @http.route(["/my/dependentes"], type="http", auth="user",
                website=True)
    def portal_dependentes(self, **kw):
        parceiro = self._gz_parceiro()
        return request.render("gz_clinica.portal_dependentes", {
            "dependentes": parceiro.gz_dependente_ids,
            # C9 (O2E): quem já tem a saída pedida mostra "Saída pedida", sem o botão
            "saida_pedida": parceiro._gz_portal_exclusoes_pendentes(),
            "referral_ativo": request.env.company.gz_referral_ativo,
            "page_name": "dependentes",
        })

    @http.route(["/my/dependentes/novo"], type="http", auth="user",
                website=True, methods=["POST"], csrf=True)
    def portal_dependente_novo(self, nome, **kw):
        """Cadastra dependente e registra a indicação.

        **É o coração do programa**: aumentar dependentes é o objetivo, e
        o caminho mais curto entre a intenção e o cadastro é este
        formulário.

        A indicação é criada como `registrada`, não confirmada — a
        recepção valida antes de creditar. Creditar no cadastro seria
        pagar por promessa, e é exatamente o que alguém explora ao
        descobrir que ganha ponto por digitar nomes.
        """
        parceiro = self._gz_parceiro()
        nome = (nome or "").strip()
        if len(nome) < 3:
            return request.redirect("/my/dependentes?erro=nome")

        Vinculo = request.env["gz.clinica.paciente.convenio"].sudo()
        do_titular = Vinculo.search([
            ("paciente_id", "=", parceiro.id),
            ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True),
        ], limit=1)
        if not do_titular:
            return request.redirect("/my/dependentes?erro=sem_convenio")
        # Savepoint: a regra do plano (trocas, quarentena, máximo de
        # dependentes) pode recusar — e aí o cadastro do dependente não
        # pode ficar pela metade. A inclusão mora num método comum
        # (27/09/2026): o autoatendimento usa o mesmo.
        try:
            with request.env.cr.savepoint():
                vinculo = Vinculo._gz_incluir_dependentes(do_titular, [{
                    "nome": nome, "telefone": kw.get("telefone"),
                    "email": kw.get("email")}], origem="portal")
        except UserError as exc:
            return request.redirect(
                "/my/dependentes?%s" % urlencode({"erro": str(exc)[:300]}))
        dependente = vinculo.paciente_id
        _logger.info(
            "GZ portal: %s cadastrou o dependente %s.",
            parceiro.display_name, dependente.display_name)
        return request.redirect("/my/dependentes?ok=1")

    @http.route(["/my/dependentes/<int:dependente_id>/desvincular"],
                type="http", auth="user", website=True,
                methods=["POST"], csrf=True)
    def portal_desvincular(self, dependente_id, **kw):
        """C9 (onda 2, O2E): PEDE a saída do dependente — não tira ninguém.

        Antes gravava `ativo=False` em `sudo`, sem termo e sem lembrete à cooperativa (ENG-2,
        SEG-8). Agora o modelo cria o pedido de exclusão (o termo que o titular assina; a saída e
        o aviso à cooperativa vêm da assinatura, pelo caminho de sempre). A rota mantém o endereço
        antigo (páginas abertas continuam funcionando).

        O id vem da URL: a autorização é do MODELO, pela família do parceiro da sessão
        (`gz_portal_pedir_exclusao`); id de quem não é dependente dele recebe a frase fixa."""
        parceiro = self._gz_parceiro()
        dependente = request.env["res.partner"].sudo().browse(dependente_id).exists()
        try:
            with request.env.cr.savepoint():
                codigo = parceiro.gz_portal_pedir_exclusao(dependente)
        except UserError as exc:
            return request.redirect(
                "/my/dependentes?%s" % urlencode({"erro": str(exc)[:300]}))
        return request.redirect("/my/dependentes?%s" % urlencode({"saida": codigo}))

    # `/my/dependentes/<id>/salvar` (celular e e-mail do dependente pelo titular) SAIU na obra
    # 0811 (Q11, ENG-CONTATO-2): era a única coisa que a rota fazia, e o contato de ninguém muda
    # pelo portal — só na recepção, pelo "Atualizar contato". Nenhuma tela a usava.

    # ── Pontos e indicação ───────────────────────────────────────────

    @http.route(["/my/pontos"], type="http", auth="user", website=True)
    def portal_pontos(self, **kw):
        """Saldo, extrato e catálogo.

        Mostra o que **vence em 30 dias** em destaque: é o número que faz
        o titular usar o programa. Sem aviso, o ponto vence e a clínica
        ganha um cliente ressentido em vez de um resgate.
        """
        parceiro = self._gz_parceiro()
        company = request.env.company
        if not company.gz_referral_ativo:
            return request.redirect("/my")

        Recompensa = request.env["gz.clinica.recompensa"].sudo()
        catalogo = []
        for recompensa in Recompensa.search(
                [("disponivel_portal", "=", True),
                 ("company_id", "=", company.id)]):
            pode, motivo = recompensa.gz_disponivel_para(parceiro)
            catalogo.append({
                "recompensa": recompensa,
                "pode": pode,
                "motivo": motivo,
            })

        return request.render("gz_clinica.portal_pontos", {
            "parceiro": parceiro,
            "saldo": parceiro.gz_pontos_saldo,
            "a_expirar": parceiro.gz_pontos_a_expirar,
            "extrato": parceiro.gz_pontos_movimento_ids[:30],
            "catalogo": catalogo,
            "indicacoes": parceiro.gz_indicacao_ids,
            "texto": company.gz_referral_texto_portal,
            "link": self._gz_link_indicacao(parceiro),
            "page_name": "pontos",
        })

    def _gz_link_indicacao(self, parceiro):
        """Link com o código. Gera na primeira visita.

        Gerar sob demanda em vez de para todo paciente evita criar
        milhares de códigos que ninguém vai usar — e o código só importa
        quando alguém abre a página.
        """
        if not parceiro.gz_referral_codigo:
            parceiro.sudo().action_gz_gerar_codigo()
        base = request.env["ir.config_parameter"].sudo().get_param(
            "web.base.url", "")
        return "%s/indique/%s" % (
            base.rstrip("/"), parceiro.gz_referral_codigo)

    @http.route(["/my/pontos/resgatar/<int:recompensa_id>"], type="http",
                auth="user", website=True, methods=["POST"], csrf=True)
    def portal_resgatar(self, recompensa_id, **kw):
        parceiro = self._gz_parceiro()
        recompensa = request.env["gz.clinica.recompensa"].sudo().browse(
            recompensa_id).exists()
        if not recompensa or not recompensa.disponivel_portal:
            return request.redirect("/my/pontos")
        try:
            resgate = request.env["gz.clinica.resgate"].sudo().gz_resgatar(
                parceiro, recompensa)
        except UserError as exc:
            # A recusa vem do modelo — saldo insuficiente, teto do mês,
            # limite por paciente — e o texto dela é o que o paciente
            # precisa ler. Reescrever aqui seria a segunda versão da
            # mesma explicação.
            _logger.info(
                "GZ portal: resgate recusado para %s — %s",
                parceiro.display_name, exc)
            return request.render("gz_clinica.portal_pontos_erro", {
                "erro": str(exc),
                "page_name": "pontos",
            })
        return request.redirect("/my/voucher/%s" % resgate.id)

    @http.route(["/my/voucher/<int:resgate_id>"], type="http",
                auth="user", website=True)
    def portal_voucher(self, resgate_id, **kw):
        parceiro = self._gz_parceiro()
        resgate = request.env["gz.clinica.resgate"].sudo().search(
            [("id", "=", resgate_id),
             ("paciente_id", "=", parceiro.id)], limit=1)
        if not resgate:
            raise AccessError(_("Voucher não encontrado."))
        return request.render("gz_clinica.portal_voucher", {
            "resgate": resgate,
            "page_name": "pontos",
        })


class GzClinicaIndicacaoPublica(http.Controller):
    """Link de indicação — a única rota pública do programa.

    `auth="public"` porque quem chega ainda não é cadastrado: é o amigo
    que recebeu o link.

    Não cria nada nem credita nada. Só guarda o código na sessão e leva
    ao cadastro — creditar aqui seria dar ponto por clique, e o primeiro
    a descobrir isso ganharia pontos infinitos abrindo o próprio link.
    """

    @http.route(["/indique/<string:codigo>"], type="http", auth="public",
                website=True, sitemap=False)
    def indicacao_publica(self, codigo, **kw):
        parceiro = request.env["res.partner"].sudo().search(
            [("gz_referral_codigo", "=", codigo)], limit=1)
        if not parceiro:
            return request.render("gz_clinica.portal_indicacao_invalida", {})

        # Na sessão, não no cadastro: quem clicou ainda não existe. O
        # vínculo vira registro quando a pessoa se cadastrar de fato.
        request.session["gz_referral_codigo"] = codigo
        return request.render("gz_clinica.portal_indicacao_convite", {
            "indicador": parceiro,
            "texto": request.env.company.gz_referral_texto_portal,
        })
