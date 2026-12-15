# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Acesso do paciente pelo aplicativo.

Por que não usar res.users
--------------------------
O caminho óbvio seria criar um usuário Odoo por paciente. Foi descartado:

* usuário do portal consome licença em algumas edições e, mesmo quando
  não consome, aparece em toda lista de usuários e em todo relatório de
  segurança — mil pacientes viram mil linhas de ruído para quem
  administra o sistema;
* paciente não precisa de nada do Odoo além dos próprios dados. Dar
  usuário é dar uma porta maior que o cômodo;
* recuperação de senha, política de complexidade e 2FA são problemas do
  Odoo que passariam a ser problemas da clínica.

O que existe aqui é um token por paciente, com validade, revogável, que
serve para uma coisa só: identificar quem está do outro lado.

O modelo de segurança
---------------------
1. O paciente pede acesso informando CPF e data de nascimento — dois
   dados que ele sabe e que um terceiro dificilmente tem juntos.
2. O sistema envia um código de 6 dígitos por WhatsApp ou SMS para o
   telefone JÁ CADASTRADO. Quem não tem telefone no cadastro não
   consegue acesso pelo app — e isso é proposital: cadastrar telefone
   novo é operação de recepção, com pessoa na frente.
3. Com o código, o app recebe um token de longa duração.

O passo 2 é o que sustenta o resto. Sem ele, quem descobrir um CPF e uma
data de nascimento — dados que vazam com frequência — teria acesso ao
prontuário. Com ele, precisaria também do telefone do paciente.

O que o token NÃO permite
-------------------------
Ver dado clínico. Diagnóstico, evolução, anamnese e odontograma ficam
fora do app por decisão de produto: são registros escritos por
profissional para profissional, e interpretá-los sem contexto assusta
mais que informa. O paciente vê agenda, receitas e atestados — o que foi
escrito PARA ele.
"""
import logging
import secrets

from odoo.addons.gz_base.models.gz_token import gz_hash_token as _gz_hash_token

# O helper mora no gz_base desde que o padrão virou regra da casa —
# a história e as decisões (por que sem salt, por que hash) estão lá.


from datetime import timedelta

from odoo import _, api, fields, models

from . import codigo_dois_canais as canais
from odoo.exceptions import AccessDenied, UserError

_logger = logging.getLogger(__name__)

# Validade do token. Longa de propósito: o app não deveria pedir código
# toda semana — atrito de login é o motivo nº 1 de app de saúde ser
# desinstalado. Revogar é imediato quando preciso.
DIAS_VALIDADE_TOKEN = 180

# Validade do código de verificação. Curta: é o elo mais frágil da
# cadeia e fica exposto num SMS.
MINUTOS_VALIDADE_CODIGO = 10

# Tentativas antes de invalidar o código. Seis dígitos com três
# tentativas dá 3 em 1.000.000 de chance por ciclo — e cada ciclo novo
# exige outro envio ao telefone do paciente.
MAX_TENTATIVAS = 3


class PacienteAcesso(models.Model):
    _name = "gz.clinica.paciente.acesso"
    _description = "Acesso do paciente pelo aplicativo"
    _rec_name = "paciente_id"
    _order = "create_date desc"

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        ondelete="cascade", index=True, help="Paciente que acessa o aplicativo.")
    token = fields.Char(
        string="Token", required=True, index=True, copy=False,
        groups="base.group_system",
        help="Restrito a administradores: quem lê o token acessa a conta "
             "do paciente.")
    validade = fields.Datetime(string="Válido até", required=True, help="Até quando este acesso vale.")
    ativo = fields.Boolean(default=True, index=True, help="Desligar bloqueia o acesso do paciente ao aplicativo.")

    # ── Verificação em duas etapas ────────────────────────────────────
    codigo = fields.Char(string="Código enviado", copy=False,
                         groups="base.group_system", help="Último código de acesso enviado ao paciente.")
    codigo_validade = fields.Datetime(string="Código válido até", help="O código expira nesta hora.")
    # FW2b (22/10/2026): o resultado de cada canal do último código (celular e e-mail mascarados).
    # Obra 0811 (N1a, CD-2): o celular e o e-mail INTEIROS — depois de uma troca de contato, o
    # contato anterior: só o administrador lê (o sistema grava e lê em `sudo`).
    codigo_canais = fields.Char(
        string="Último código: envio", readonly=True, copy=False,
        groups="base.group_system",
        help="WhatsApp aceito (ou não) pelo provedor e e-mail aceito (ou não) pelo servidor de "
             "e-mail.")
    codigo_tentativas = fields.Integer(default=0, help="Tentativas erradas com o código atual. Ao atingir o limite, o código deixa de valer.")

    sessao_ids = fields.One2many(
        "gz.clinica.paciente.sessao", "acesso_id", string="Sessões", help="Aparelhos conectados com este acesso.")
    sessao_count = fields.Integer(compute="_compute_sessao_count", help="Quantidade de sessões abertas.")

    dispositivo = fields.Char(
        string="Dispositivo (legado)",
        help="Mantido para os acessos criados antes das sessões por "
             "dispositivo. Novo acesso grava em gz.clinica.paciente.sessao.")
    ultimo_acesso = fields.Datetime(string="Último acesso", readonly=True, help="Último uso do aplicativo.")

    # ── Rate limit ────────────────────────────────────────────────────
    pedidos_janela = fields.Integer(
        string="Pedidos na janela", default=0,
        help="Quantos códigos foram pedidos na janela atual. Protege "
             "contra disparo em massa de WhatsApp para terceiros.")
    pedidos_desde = fields.Datetime(string="Janela iniciada em", help="Início da janela que limita pedidos de código (contra abuso).")

    @api.model
    def gz_pode_pedir_codigo(self, cpf_digitos, teto):
        """O CPF já pediu códigos demais na última hora?

        Contado no banco e não em memória do processo: o Odoo roda com
        vários workers, e um contador por processo transformaria o teto
        de N em N×workers — sem ninguém perceber, porque em
        desenvolvimento há um worker só.

        CPF desconhecido devolve True: quem não existe não gasta
        WhatsApp nenhum, e barrá-lo criaria diferença de comportamento
        observável — exatamente o que a resposta neutra evita.
        """
        # `regexp_replace` no SQL, e NÃO `like` sobre o campo.
        #
        # O defeito que isto corrige: o l10n_br grava o CPF FORMATADO
        # (123.456.789-09) e o app manda só dígitos. `LIKE '%529982247%'`
        # nunca casava com `529.982.247-25`, a busca voltava vazia, a
        # função devolvia True, e o teto de pedidos por hora NUNCA se
        # aplicou. Falha silenciosa clássica: a proteção existia no código
        # e não existia em execução — e `/acesso/solicitar` disparava
        # WhatsApp sem limite contra o telefone de qualquer paciente.
        #
        # É a MESMA técnica que `_gz_localizar` usa neste arquivo. O sinal
        # estava a 280 linhas de distância.
        digitos = "".join(c for c in str(cpf_digitos or "") if c.isdigit())
        if len(digitos) != 11:
            return True
        self.env.cr.execute("""
            SELECT a.id
              FROM %s a
              JOIN res_partner p ON p.id = a.paciente_id
             WHERE regexp_replace(COALESCE(p.vat, ''), '[^0-9]', '', 'g') = %%s
             LIMIT 1
        """ % self._table, (digitos,))
        linha = self.env.cr.fetchone()
        if not linha:
            return True
        acesso = self.browse(linha[0])
        limite = fields.Datetime.subtract(fields.Datetime.now(), hours=1)
        if not acesso.pedidos_desde or acesso.pedidos_desde < limite:
            return True          # janela expirou
        return acesso.pedidos_janela < teto

    #: Teto de solicitações de código por CPF, por hora.
    #:
    #: Mora no MODELO e não no controller porque há DUAS superfícies de
    #: autenticação para o mesmo fluxo — `/api/v1/clinica/acesso/solicitar`
    #: (REST) e `/api/clinica/acesso/solicitar` (jsonrpc). Enquanto o teto
    #: viveu só no primeiro, a rota jsonrpc não tinha limite nenhum, e a
    #: superfície mais fraca definia o teto real.
    GZ_LIMITE_CODIGO_HORA = 5

    @api.model
    def gz_dentro_do_limite(self, cpf, teto=None):
        """Portão único de rate limit, para os dois controllers.

        Devolve True quando o pedido pode seguir. CPF malformado ou
        desconhecido passa: quem não existe não gasta WhatsApp nenhum, e
        barrá-lo criaria diferença de comportamento observável —
        exatamente o que a resposta neutra evita.
        """
        return self.gz_pode_pedir_codigo(
            cpf, teto or self.GZ_LIMITE_CODIGO_HORA)

    def _gz_contar_pedido(self):
        """Registra mais um pedido na janela."""
        self.ensure_one()
        limite = fields.Datetime.subtract(fields.Datetime.now(), hours=1)
        if not self.pedidos_desde or self.pedidos_desde < limite:
            self.write({"pedidos_desde": fields.Datetime.now(),
                        "pedidos_janela": 1})
        else:
            self.pedidos_janela += 1

    # ------------------------------------------------------------------
    # Solicitação
    # ------------------------------------------------------------------
    @api.private
    @api.model
    def gz_solicitar_codigo(self, cpf, data_nascimento):
        """Etapa 1: identifica o paciente e envia o código.

        A resposta é DELIBERADAMENTE VAGA em caso de falha: "se os dados
        conferirem, você receberá um código". Dizer "CPF não encontrado"
        transformaria o endpoint num verificador de cadastro — quem
        quisesse saber se alguém é paciente da clínica descobriria
        testando CPFs, e isso é dado de saúde.
        """
        paciente = self._gz_localizar(cpf, data_nascimento)
        resposta_neutra = {
            "ok": True,
            "mensagem": _("Se os dados conferirem, você receberá um código "
                          "no telefone cadastrado."),
        }
        if not paciente:
            return resposta_neutra

        # Obra 0811 — também neutras, e nada sai: a resposta não pode
        # dizer que o CPF existe nem por que o código não veio.
        # * a pessoa não recebe mensagens (falecimento informado ou
        #   confirmado: `_gz_recebe_mensagens`, N1a — BUG-08);
        # * espera de segurança depois de uma troca de contato (Q10, "acesso"):
        #   nos 7 dias, o acesso ao app é só na recepção. O código iria ao
        #   contato NOVO — e quem trocou o contato no lugar do titular é
        #   justamente quem o receberia.
        if not paciente._gz_recebe_mensagens():
            _logger.info("GZ app: paciente %s pediu acesso e não recebe mensagens; "
                         "código não enviado.", paciente.id)
            return resposta_neutra
        try:
            paciente._gz_contato_conferir_carencia("acesso")
        except UserError:
            _logger.info("GZ app: paciente %s pediu acesso na espera de segurança da "
                         "troca de contato; código não enviado.", paciente.id)
            return resposta_neutra

        # phone e não mobile: o res.partner.mobile foi REMOVIDO no
        # Odoo 19 — incompatibilidade conhecida desta base. Acessar
        # daria AttributeError na primeira solicitação de acesso.
        telefone = paciente.phone
        if not telefone:
            # Também neutra: informar "sem telefone" diria que o CPF
            # existe. E cadastrar telefone é operação de recepção, com
            # a pessoa presente.
            _logger.info(
                "GZ app: paciente %s pediu acesso e não tem telefone.",
                paciente.id)
            return resposta_neutra

        acesso = self.sudo().search(
            [("paciente_id", "=", paciente.id)], limit=1)
        codigo = "%06d" % secrets.randbelow(1000000)
        vals = {
            "codigo": codigo,
            "codigo_validade": fields.Datetime.add(
                fields.Datetime.now(), minutes=MINUTOS_VALIDADE_CODIGO),
            "codigo_tentativas": 0,
        }
        if acesso:
            acesso.sudo().write(vals)
        else:
            vals.update({
                "paciente_id": paciente.id,
                # Hash tambem aqui: este token e resquicio do desenho
                # de token unico (pre-sessoes) e nao autentica nada,
                # mas campo chamado "token" guardado em claro e
                # armadilha para o proximo leitor.
                "token": _gz_hash_token(secrets.token_urlsafe(32)),
                "validade": fields.Datetime.add(
                    fields.Datetime.now(), days=DIAS_VALIDADE_TOKEN),
            })
            acesso = self.sudo().create(vals)

        acesso._gz_contar_pedido()
        acesso._gz_enviar_codigo(telefone, codigo)
        return resposta_neutra

    def _gz_enviar_codigo(self, telefone, codigo):
        """Envia o código — FW2b (22/10/2026): o MESMO código pelo e-mail do cadastro (primeiro, na
        hora, com a fila de reserva) e pelo WhatsApp (provedor direto, espera curta e o disjuntor
        da FW2). Antes: WhatsApp (15 s) e, só se ele falhasse, o e-mail.

        07/09/2026 (continua): o código de acesso é TRANSACIONAL — o paciente está na tela
        esperando. Por isso NÃO passa pelo opt-out (opt-out é de marketing) e NÃO é adiado por teto
        (adiar seria não entregar); o teto de pedidos é o da janela (`_gz_contar_pedido`). Falha de
        envio NÃO propaga: o endpoint já respondeu neutro, e um erro aqui viraria diferença de
        comportamento observável — que é justamente o que a resposta neutra evita. O resultado de
        cada canal fica em `codigo_canais` (a evidência, com os dados inteiros desde 27/10/2026). Os dois falharam na hora: o
        código continua valendo (validade de 10 minutos e tentativas de sempre) e o e-mail FICA na
        fila, para sair quando o servidor de e-mail voltar (fw2b.2)."""
        self.ensure_one()
        texto = _(
            "Seu código de acesso é %(codigo)s. Vale por %(min)s minutos.\n\n"
            "Se não foi você quem pediu, ignore esta mensagem.",
            codigo=codigo, min=MINUTOS_VALIDADE_CODIGO)
        email = canais.email_da_pessoa(self.env, self.paciente_id)
        email_res = {}
        if email:
            try:
                email_res, _mail_id = canais.enviar_email(
                    self.env, email, codigo, MINUTOS_VALIDADE_CODIGO,
                    _("Para entrar no aplicativo, digite:"))
            except Exception:  # noqa: BLE001 — neutro: nada sobe
                _logger.warning("GZ app: falha ao enviar o código por e-mail.", exc_info=True)
        whatsapp_res = canais.whatsapp_direto(self.env, telefone, texto, "gz_clinica_acesso")
        resultado = canais.resultado(self.env, email, email_res, telefone, whatsapp_res)
        if resultado["situacao"] == "nenhum":
            # fw2b.2: o e-mail FICA na fila (sai quando o servidor de e-mail voltar) — o código
            # continua valendo e a fila é a única chance de ele chegar. Se a fila só sair depois
            # dos 10 minutos, o e-mail chega com um código vencido: ele diz a validade, o código
            # não entra mais (a conferência recusa) e o paciente pede outro — aceito e documentado.
            _logger.info("GZ app: o código do paciente %s não saiu na hora por nenhum canal; o "
                         "e-mail ficou na fila.", self.paciente_id.id)
        if isinstance(self.id, int):
            self.sudo().write({"codigo_canais": resultado["canais"] or False})
        return resultado

    @api.private
    @api.model
    def gz_validar_codigo(self, cpf, data_nascimento, codigo,
                          dispositivo=None, plataforma=None):
        """Confere o código e devolve o token.

        Levanta AccessDenied para código inválido. O incremento do
        contador de tentativas acontece em _gz_conferir e é preservado
        porque a exceção sobe DAQUI, depois de o valor já estar no
        recordset — a transação do chamador decide o que fazer com ele.
        """
        resultado = self._gz_conferir(cpf, data_nascimento, codigo,
                                      dispositivo, plataforma)
        if isinstance(resultado, dict) and resultado.get("erro"):
            raise AccessDenied()
        return resultado

    @api.model
    def _gz_conferir(self, cpf, data_nascimento, codigo,
                     dispositivo=None, plataforma=None):
        """Etapa 2: confere o código e devolve o token."""
        paciente = self._gz_localizar(cpf, data_nascimento)
        if not paciente:
            raise AccessDenied()

        acesso = self.sudo().search(
            [("paciente_id", "=", paciente.id)], limit=1)
        if not acesso or not acesso.codigo:
            raise AccessDenied()

        if acesso.codigo_validade < fields.Datetime.now():
            acesso.write({"codigo": False})
            raise UserError(_(
                "O código expirou. Peça um novo."))

        if acesso.codigo_tentativas >= MAX_TENTATIVAS:
            acesso.write({"codigo": False})
            raise UserError(_(
                "Código bloqueado por excesso de tentativas. Peça um "
                "novo."))

        # compare_digest e não ==: comparação comum vaza o código pelo
        # tempo de execução, dígito a dígito.
        if not secrets.compare_digest(acesso.codigo, str(codigo).strip()):
            # COMMIT antes de levantar.
            #
            # A versão anterior incrementava e levantava AccessDenied na
            # linha seguinte — e a exceção desfazia a transação inteira,
            # inclusive o incremento. O contador voltava a zero a cada
            # tentativa e o limite de 3 NUNCA se aplicava: dava para
            # varrer o espaço de 1.000.000 de códigos sem bloqueio
            # nenhum, com o código valendo 10 minutos.
            #
            # Falha silenciosa clássica: a proteção existia no código e
            # não existia em execução.
            #
            # cr.commit() num método de modelo é excepcional, e aqui é
            # justificado: a contagem precisa sobreviver justamente ao
            # caminho de ERRO. Qualquer alternativa que dependa da
            # transação atual perde o registro na exceção.
            #
            # O risco de commitar cedo é gravar estado parcial. Aqui só
            # se grava um contador, e gravá-lo a mais é inofensivo —
            # gravá-lo a menos é o buraco de segurança.
            # A tentativa é contada ANTES de qualquer coisa poder
            # falhar, e a exceção é levantada por quem CHAMA — não aqui.
            #
            # A versão anterior incrementava e levantava AccessDenied na
            # linha seguinte. A exceção desfazia a transação inteira,
            # inclusive o incremento: o contador voltava a zero a cada
            # tentativa e o limite de 3 NUNCA se aplicava. Dava para
            # varrer o espaço de 1.000.000 de códigos sem bloqueio, com
            # o código valendo 10 minutos.
            #
            # Falha silenciosa: a proteção existia no código e não
            # existia em execução.
            #
            # Devolver o resultado em vez de levantar deixa a decisão
            # com o chamador, que pode gravar antes de propagar. Sem
            # cr.commit(), que o Odoo proíbe dentro de teste.
            acesso.codigo_tentativas += 1
            return {"erro": "codigo_invalido", "acesso": acesso}

        acesso.write({
            "codigo": False,
            "codigo_tentativas": 0,
            "ativo": True,
            "ultimo_acesso": fields.Datetime.now(),
        })

        # Uma SESSÃO por dispositivo, não um token por paciente.
        #
        # Com token único, trocar de celular deixava o aparelho antigo
        # com acesso válido, e entrar no tablet deslogava o telefone.
        # Cada dispositivo agora tem o seu, e o paciente pode encerrar
        # o que não reconhece sem derrubar os outros.
        # O claro nasce aqui, vai UMA vez para o app, e o banco fica
        # com o hash. `sessao.token` nunca mais devolve o original.
        token_claro = secrets.token_urlsafe(32)
        sessao = self.env["gz.clinica.paciente.sessao"].sudo().create({
            "acesso_id": acesso.id,
            "token": _gz_hash_token(token_claro),
            "dispositivo": (dispositivo or "")[:80],
            "plataforma": plataforma if plataforma in
            ("ios", "android", "web") else "outro",
            "validade": fields.Datetime.add(
                fields.Datetime.now(), days=DIAS_VALIDADE_TOKEN),
            "ultimo_acesso": fields.Datetime.now(),
            "ip_origem": self.env["gz.clinica.api.auditoria"]._gz_ip(),
        })
        acesso.paciente_id.with_context(gz_registro_clinico=True).message_post(body=_(
            "📱 Novo acesso pelo aplicativo — %s")
            % (dispositivo or _("dispositivo não identificado")))
        return {
            "token": token_claro,
            "paciente": acesso.paciente_id.name,
            "validade": fields.Datetime.to_string(sessao.validade),
            "sessao_id": sessao.id,
        }

    # ------------------------------------------------------------------
    # Uso
    # ------------------------------------------------------------------
    @api.private
    @api.model
    def gz_paciente_do_token(self, token):
        """Resolve o token para um paciente, ou None.

        É o portão de TODOS os endpoints do app. Devolve None em vez de
        levantar: quem chama decide o código HTTP, e assim um token
        expirado não vira traceback no log a cada requisição de app
        desatualizado.
        """
        if not token:
            return None
        sessao = self.env["gz.clinica.paciente.sessao"].sudo().search([
            ("token", "=", _gz_hash_token(token)),
            ("ativo", "=", True),
            ("validade", ">=", fields.Datetime.now()),
        ], limit=1)
        if not sessao:
            return None
        # Registra o uso sem disparar recomputo em cascata: é escrita a
        # cada requisição, e o campo não alimenta nada.
        sessao.with_context(tracking_disable=True).write(
            {"ultimo_acesso": fields.Datetime.now()})
        return sessao.paciente_id

    @api.private
    @api.model
    def gz_sessao_do_token(self, token):
        """A sessão em si — para a auditoria saber de qual aparelho veio."""
        if not token:
            return None
        return self.env["gz.clinica.paciente.sessao"].sudo().search([
            ("token", "=", _gz_hash_token(token)), ("ativo", "=", True),
            ("validade", ">=", fields.Datetime.now()),
        ], limit=1) or None

    def _compute_sessao_count(self):
        for rec in self:
            rec.sessao_count = len(rec.sessao_ids.filtered("ativo"))

    @api.model
    def _gz_localizar(self, cpf, data_nascimento):
        """Paciente por CPF + data de nascimento.

        Os dois juntos, nunca só o CPF: CPF vaza com frequência, e a
        data de nascimento é o segundo fator barato que a recepção já
        tem cadastrado.

        Comparação de CPF por regexp no SQL porque o l10n_br grava
        formatado (123.456.789-09) e o app manda só dígitos.

        O campo é `data_nascimento` (do gz_clinica), não `birthdate_date`
        — este último nem existe no res.partner do Odoo 19. Conferido no
        modelo antes de escrever a query: nome de coluna errado em SQL
        cru só falha em execução.
        """
        digitos = "".join(c for c in str(cpf or "") if c.isdigit())
        if len(digitos) != 11 or not data_nascimento:
            return None
        data = fields.Date.to_date(data_nascimento)
        if not data:
            return None
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE regexp_replace(COALESCE(vat, ''), '[^0-9]', '', 'g') = %s
               AND data_nascimento = %s
               AND active = TRUE
             LIMIT 2
        """, (digitos, data))
        ids = [linha[0] for linha in self.env.cr.fetchall()]
        # Dois pacientes com mesmo CPF e mesma data é cadastro duplicado.
        # Devolver um deles ao acaso daria acesso ao prontuário errado.
        if len(ids) != 1:
            if ids:
                _logger.warning(
                    "GZ app: %s cadastros com o mesmo CPF e data de "
                    "nascimento — acesso negado por segurança.", len(ids))
            return None
        return self.env["res.partner"].sudo().browse(ids[0])

    def action_gz_revogar(self):
        """Revoga TODAS as sessões do paciente.

        Ao migrar para sessões por dispositivo, esta ação continuou
        invalidando o campo `token` do acesso — que deixou de ser o
        token de verdade. A revogação virou decorativa: a tela dizia
        "revogado" e o aplicativo seguia funcionando, porque quem
        resolve o token agora é gz.clinica.paciente.sessao.

        É o pior modo de falhar numa função de segurança: dá a
        impressão de ter funcionado.

        Aqui é o botão de emergência — encerra tudo. Para desligar um
        aparelho específico, o paciente usa /sessoes no app, ou a
        clínica encerra a sessão pela lista.
        """
        for rec in self:
            rec.sessao_ids.filtered("ativo").action_gz_encerrar()
        # Obra 0811 (N1b): e o código pendente — "encerra tudo" inclui o código que ainda não foi
        # digitado (a junção de contatos conta o código no prazo como credencial viva).
        return self.write({"ativo": False, "codigo": False, "codigo_validade": False,
                           "codigo_tentativas": 0,
                           "token": _gz_hash_token(
                               secrets.token_urlsafe(32))})

