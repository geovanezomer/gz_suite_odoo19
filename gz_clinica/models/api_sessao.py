# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Sessões por dispositivo, auditoria de acesso e idempotência.

Três lacunas que uma API de dado de saúde não pode ter.

1. Auditoria — é obrigação legal
--------------------------------
A LGPD trata dado de saúde como SENSÍVEL e exige registro de quem
acessou o quê. A API lia receita, atestado e histórico sem deixar
rastro.

Se houver incidente — token vazado, acesso indevido —, a clínica
precisa responder *quem* acessou *o que* e *quando*. Sem o registro,
não há resposta possível, e a ausência dela é o problema.

2. Um token por paciente quebra na prática
-------------------------------------------
O modelo tinha um registro de acesso por paciente. Consequências reais:

* troca de celular e o token continua válido no aparelho vendido;
* usa celular e tablet, e entrar num desloga o outro;
* revogar por perda mata todos os dispositivos.

Agora é uma SESSÃO por dispositivo, com nome e último acesso — o padrão
de "sessões ativas" que qualquer app de banco tem, e que permite ao
paciente encerrar a que ele não reconhece.

3. Idempotência — sem ela, rede ruim duplica agendamento
---------------------------------------------------------
O paciente toca "Agendar", a rede oscila, o app não recebe resposta e
tenta de novo. Duas consultas para o mesmo horário.

O cabeçalho Idempotency-Key resolve: o app manda um identificador por
operação, o servidor guarda o resultado da primeira e devolve o mesmo
na repetição. Sem isso, toda escrita em rede móvel é uma aposta.
"""
import logging
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from .gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)

# Quanto tempo guardar a auditoria. Dois anos cobre o prazo em que a
# clínica pode ser questionada sobre acesso a prontuário, sem deixar a
# tabela crescer para sempre.
DIAS_RETENCAO_AUDITORIA = 730

# Janela de validade da chave de idempotência. Curta de propósito: ela
# existe para cobrir retentativa de rede, que acontece em segundos —
# não para memorizar operação de ontem.
HORAS_IDEMPOTENCIA = 24


class PacienteSessao(models.Model):
    _name = "gz.clinica.paciente.sessao"
    _description = "Sessão de aplicativo do paciente"
    _order = "ultimo_acesso desc"
    _rec_name = "dispositivo"

    acesso_id = fields.Many2one(
        "gz.clinica.paciente.acesso", string="Acesso", required=True,
        ondelete="cascade", index=True, help="Acesso do paciente ao qual a sessão pertence.")
    paciente_id = fields.Many2one(
        related="acesso_id.paciente_id", store=True, index=True)

    token = fields.Char(
        string="Token", required=True, index=True, copy=False,
        groups="base.group_system",
        help="Restrito a administradores: quem lê o token acessa a "
             "conta do paciente.")
    dispositivo = fields.Char(
        string="Dispositivo",
        help="Nome enviado pelo app — 'iPhone de Maria', 'Galaxy A54'. "
             "É o que permite ao paciente reconhecer a sessão que ele "
             "não lembra de ter aberto.")
    plataforma = fields.Selection(
        [("ios", "iOS"), ("android", "Android"),
         ("web", "Navegador"), ("outro", "Outro")],
        string="Plataforma", default="outro", help="Aparelho usado na sessão.")
    validade = fields.Datetime(string="Válido até", required=True, help="A sessão expira nesta data.")
    ativo = fields.Boolean(default=True, index=True, help="Desligar desconecta este aparelho.")
    ultimo_acesso = fields.Datetime(string="Último acesso", readonly=True, help="Último uso da sessão.")
    ip_origem = fields.Char(string="IP de origem", readonly=True, help="Endereço de rede de onde a sessão foi aberta.")

    def action_gz_encerrar(self):
        """Encerra esta sessão apenas.

        Uma de cada vez, e não todas: revogar tudo por causa de um
        aparelho perdido obrigaria o paciente a refazer o acesso em
        todos os outros — atrito desnecessário no momento em que ele já
        está preocupado.
        """
        for rec in self:
            # O token e trocado ao encerrar para que o antigo morra na
            # hora, mesmo se a validade ainda nao venceu. Passa pelo
            # mesmo hash da criacao — o modelo nunca guarda claro.
            from .paciente_acesso import _gz_hash_token
            rec.write({"ativo": False,
                       "token": _gz_hash_token(
                           secrets.token_urlsafe(32))})
            rec.paciente_id.with_context(gz_registro_clinico=True).message_post(body=_(
                "📱 Sessão encerrada: %s") % (rec.dispositivo or _("sem nome")))
        return True


class ApiAuditoria(models.Model):
    _name = "gz.clinica.api.auditoria"
    _description = "Registro de acesso pela API"
    _order = "create_date desc"
    _rec_name = "endpoint"

    # `set null`, NÃO `cascade`.
    #
    # Com cascade, apagar o parceiro apagava o rastro de acesso a dado de
    # saúde — que é exatamente o registro que a LGPD exige guardar, e o
    # que uma investigação de incidente vai procurar. Quem quisesse sumir
    # com o histórico apagaria o paciente.
    #
    # O nome fica em `paciente_nome`, pela mesma razão que `dispositivo`
    # é copiado em vez de relacionado: a auditoria precisa sobreviver ao
    # que ela audita.
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", index=True, ondelete="set null", help="Paciente cujos dados foram acessados pela API.")
    paciente_nome = fields.Char(
        string="Paciente (nome no momento)", readonly=True,
        help="Copiado do cadastro no momento do acesso. Sobrevive à "
             "exclusão do parceiro, que é quando o registro mais importa.")
    sessao_id = fields.Many2one(
        "gz.clinica.paciente.sessao", string="Sessão", ondelete="set null", help="Sessão que fez o acesso.")
    dispositivo = fields.Char(
        string="Dispositivo", readonly=True,
        help="Copiado da sessão, não relacionado: a sessão pode ser "
             "apagada, e a auditoria precisa sobreviver a isso — é o "
             "propósito dela.")
    endpoint = fields.Char(string="Endpoint", required=True, index=True, help="Endereço da API chamado.")
    metodo = fields.Char(string="Método HTTP", help="Tipo da chamada (GET, POST...).")
    status = fields.Integer(string="Status devolvido", index=True, help="Resposta devolvida (200 = sucesso).")
    ip_origem = fields.Char(string="IP", help="Endereço de rede da chamada.")
    recurso = fields.Char(
        string="Recurso acessado",
        help="Quando aplicável, qual registro foi lido ou alterado.")

    def write(self, vals):
        """Registro de acesso a dado de saúde não se edita.

        O ACL deixou de dar `perm_write`, mas ACL não alcança
        `base.group_system` — e é o administrador quem teria motivo para
        editar. Mesmo padrão de `gz.clinica.acesso.log`, que já resolvia
        isto para o acesso pela tela; faltava para o acesso pela API.
        """
        raise UserError(_(
            "Registros de acesso pela API não podem ser alterados. "
            "Auditoria editável não responde a incidente nenhum."))

    def unlink(self):
        """Expurgo é por retenção e por idade, no cron — não à mão.

        `_gc_auditoria` já faz isso com teto por rodada; ele usa
        `sudo()` com o contexto de expurgo, que esta guarda respeita.
        """
        if not gz_marca(self.env, "gz_expurgo_retencao"):
            raise UserError(_(
                "Registros de acesso pela API não podem ser excluídos "
                "individualmente. O expurgo por retenção é feito pelo "
                "cron, com critério de idade."))
        return super().unlink()

    @api.private
    @api.model
    def gz_registrar(self, paciente, sessao, endpoint, metodo, status,
                     recurso=None):
        """Grava o acesso.

        Nunca levanta exceção: falha ao auditar não pode derrubar o
        atendimento ao paciente. O erro vai para o log do servidor, que
        é onde alguém vai procurar se a auditoria parar de registrar.

        O savepoint é o que torna o "nunca levanta" verdadeiro: sem ele,
        uma falha de BANCO no INSERT era engolida pelo Python, mas o
        PostgreSQL abortava a transação inteira e o comando seguinte da
        mesma requisição caía com "current transaction is aborted" —
        a auditoria derrubava a resposta ao paciente, só que um passo
        depois e com o erro apontando para outro lugar.
        """
        try:
            with self.env.cr.savepoint():
                return self.sudo().create({
                    "paciente_id": paciente.id if paciente else False,
                    # Nome COPIADO, não relacionado: o `paciente_id` é
                    # `set null` justamente para que o registro sobreviva
                    # à exclusão do cadastro, e um registro que sobrevive
                    # sem dizer de quem era não serve para nada.
                    "paciente_nome": (paciente.name or "") if paciente else "",
                    "sessao_id": sessao.id if sessao else False,
                    "dispositivo": (sessao.dispositivo or "") if sessao else "",
                    "endpoint": endpoint,
                    "metodo": metodo,
                    "status": status,
                    "ip_origem": self._gz_ip(),
                    "recurso": recurso or False,
                })
        except Exception:  # noqa: BLE001
            _logger.exception("API v1: falha ao gravar auditoria de %s",
                              endpoint)
            return self.browse()

    @api.model
    def _gz_ip(self):
        from odoo.http import request
        if not request:
            return ""
        # X-Forwarded-For quando há proxy à frente; sem ele o IP
        # registrado seria sempre o do nginx, e a auditoria não diria
        # nada sobre a origem real.
        encaminhado = request.httprequest.headers.get("X-Forwarded-For", "")
        return (encaminhado.split(",")[0].strip()
                or request.httprequest.remote_addr or "")

    @api.model
    def _cron_gz_limpar(self):
        """Remove registros antigos.

        Auditoria que cresce para sempre vira problema de
        armazenamento e de LGPD ao mesmo tempo — guardar dado além da
        finalidade também é irregular.
        """
        limite = fields.Datetime.subtract(
            fields.Datetime.now(), days=DIAS_RETENCAO_AUDITORIA)
        # Teto por rodada: expurgo sem limite numa base antiga carrega
        # a tabela inteira em memória e o `unlink` de dezenas de
        # milhares num só golpe segura a transação por minutos.
        #
        # Roda todo dia — o que sobrar sai na próxima.
        # `gz_expurgo_retencao` no contexto: o `unlink` do modelo recusa
        # exclusão avulsa, e este É o caminho legítimo — critério de
        # idade, teto por rodada, sem escolher registro. A sentinela do
        # servidor (FH1): o `True` de uma RPC não vale.
        antigos = self.sudo().with_context(
            gz_expurgo_retencao=MARCA).search(
            [("create_date", "<", limite)], limit=5000)
        if antigos:
            _logger.info("API v1: removendo %s registros de auditoria "
                         "com mais de %s dias.",
                         len(antigos), DIAS_RETENCAO_AUDITORIA)
            antigos.unlink()
        return True


class ApiIdempotencia(models.Model):
    _name = "gz.clinica.api.idempotencia"
    _description = "Chave de idempotência da API"
    _order = "create_date desc"
    _rec_name = "chave"

    chave = fields.Char(string="Chave", required=True, index=True, help="Identificador que impede a mesma operação de ser gravada duas vezes em reenvio.")
    paciente_id = fields.Many2one("res.partner", required=True, index=True)
    endpoint = fields.Char(string="Endpoint", required=True, help="Endereço da API da operação.")
    resposta = fields.Text(string="Resposta gravada", help="Resposta devolvida na primeira vez, repetida nos reenvios.")
    status = fields.Integer(string="Status devolvido", help="Status devolvido na primeira vez.")

    _chave_por_paciente = models.Constraint(
        "UNIQUE(chave, paciente_id)",
        "Chave de idempotência repetida para o mesmo paciente.")

    @api.private
    @api.model
    def gz_buscar(self, chave, paciente, endpoint):
        """Devolve a resposta já dada para esta chave, se houver.

        Escopo por PACIENTE e não global: dois apps podem gerar o mesmo
        UUID por azar improvável, mas também por bug de biblioteca. Se
        a chave fosse global, o paciente B receberia a resposta do
        paciente A — vazamento de dado de saúde por colisão.
        """
        if not chave:
            return None
        limite = fields.Datetime.subtract(
            fields.Datetime.now(), hours=HORAS_IDEMPOTENCIA)
        registro = self.sudo().search([
            ("chave", "=", chave),
            ("paciente_id", "=", paciente.id),
            ("create_date", ">=", limite),
        ], limit=1)
        if not registro:
            return None
        if registro.endpoint != endpoint:
            # Mesma chave em endpoint diferente é erro do cliente —
            # devolver a resposta do outro endpoint seria pior que
            # recusar.
            return {"conflito": True}
        import json
        try:
            return {"resposta": json.loads(registro.resposta or "{}"),
                    "status": registro.status}
        except ValueError:
            return None

    @api.private
    @api.model
    def gz_gravar(self, chave, paciente, endpoint, resposta, status):
        """Memoriza a resposta da operação. Nunca levanta.

        Devolve True quando gravou e False quando não gravou (sem chave,
        ou a chave já estava gravada). False numa requisição que acabou
        de executar a operação quer dizer que OUTRA requisição com a
        mesma chave terminou antes — quem chama pode desfazer a própria
        operação e devolver a resposta memorizada (`gz_buscar`).
        """
        if not chave:
            return False
        import json
        try:
            # Savepoint: a perda no UNIQUE é falha de BANCO. Sem ele, o
            # `except` engolia o Python, mas o PostgreSQL deixava a
            # transação abortada, e o resto da requisição falhava (ou
            # o commit virava ROLLBACK em silêncio, com o app recebendo
            # o id de uma consulta que não existe).
            with self.env.cr.savepoint():
                self.sudo().create({
                    "chave": chave,
                    "paciente_id": paciente.id,
                    "endpoint": endpoint,
                    "resposta": json.dumps(resposta, default=str),
                    "status": status,
                })
            return True
        except Exception:  # noqa: BLE001
            # Corrida entre duas requisições simultâneas com a mesma
            # chave: a segunda perde na constraint. Não é erro — é
            # exatamente o caso que a idempotência existe para tratar.
            _logger.info("API v1: chave de idempotência já gravada (%s).",
                         chave)
            return False

    @api.model
    def _cron_gz_limpar(self):
        limite = fields.Datetime.subtract(
            fields.Datetime.now(), hours=HORAS_IDEMPOTENCIA * 2)
        # Mesmo teto do expurgo de auditoria. Chaves de idempotência
        # acumulam rápido — uma por requisição —, e é a tabela com mais
        # chance de crescer sem ninguém perceber.
        antigas = self.sudo().search(
            [("create_date", "<", limite)], limit=5000)
        if antigas:
            antigas.unlink()
        return True
