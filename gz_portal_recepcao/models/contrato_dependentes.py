# -*- coding: utf-8 -*-
"""O "Contrato de Dependentes" (F14/F15; FR0 §3): a recepcionista digita tudo (titular, CPF,
nascimento, celular da própria pessoa, e-mail ou "Não tem e-mail" com o motivo — A8/H3 —, CEP,
endereço, UC, as fotos pela câmera do balcão, os dependentes com o CPF por idade), revisa com a
pessoa e "Salva e envia o link". A pessoa abre o link no PRÓPRIO celular, recebe o código, revisa e
assina — a prova jurídica do autoatendimento intacta.

**O caminho é o do site, chamado pelo servidor** (chama, não copia):

1. `_gz_pedido_novo` (gancho H2): a decisão "cadastro novo ou inclusão" pelo CPF, o pedido já em
   "Preenchendo" com o celular digitado e a nota "Contrato preenchido pela recepção por X";
2. as fotos: `gz_capturar_foto` (gancho H1, com a marca da área) — a nota "Capturado no balcão";
3. `_gz_salvar_titular` (a regra da página, com `sem_email_motivo`, H3) — só no cadastro novo;
4. `_gz_validar_dependentes_do_site` (CPF por idade, F7) e `_gz_incluir` (o contato pendente, o
   vínculo inativo, o termo, o "recebido" na fila);
5. o "recebido" com o link pessoal SAI NA HORA (`_gz_avisar(..., imediato=True)`, fora da janela de
   horário): a pessoa costuma estar no balcão esperando. Momento desligado na unidade: nada sai.
6. o lead do CRM nasce como no fluxo normal (D-R2), com a origem "Recepção" (`utm.source`).

**O que a área NUNCA faz**: chamar `_gz_autenticar_navegador` ou `_gz_assinar_com_sessao`, ver ou
guardar o código, ou a sessão de assinatura. O código vai ao celular digitado e é conferido no
aparelho da pessoa, onde ela assina (FR0 §3, "Regra para o R2").

O celular: num CPF que já tem cadastro com celular, o número digitado tem de ser O DO CADASTRO — a
troca de celular é o "Atualizar contato", presencial, com o código no celular novo (obra 0811). O
celular de OUTRO contato da base segue, com o aviso na conferência (Q3: a regra única do núcleo,
`res.partner._gz_celular_conferir`); o de alguém da equipe é recusado.
"""
from odoo import api, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.controllers.main import MAX_DEPENDENTES
from odoo.addons.gz_clinica_adesao.models.cadastro import CANAL_EQUIPE
from odoo.addons.gz_clinica_adesao.models.adesao import celular_do_cadastro, so_digitos
from odoo.addons.gz_clinica_adesao.models.rotinas import chave_celular

from .adesao_campos import MARCA_CAPTURA

ORIGEM_PAGINA = "Gestão de Contratos (recepção)"
#: as fotos do Contrato de Dependentes (a câmera do balcão; opcionais: a pessoa pode mandar depois)
FOTOS_DO_CONTRATO = ("foto_conta", "foto_documento", "foto_documento_verso")
TIPOS_DOCUMENTO = (("cnh", "CNH"), ("rg", "RG"), ("cin", "Carteira de Identidade Nacional (CIN)"))
CONTRATOS_POR_HORA = 30
#: R2-B1: o CPF com cadastro ou pedido de OUTRA unidade — nada de lá (número, final do celular)
TEXTO_OUTRA_UNIDADE = ("Este CPF já tem cadastro ou pedido em outra unidade da Convsul. Fale com o "
                       "gestor.")
#: FR9: o motivo do "sem e-mail" no contrato salvo para assinatura em papel
TEXTO_SEM_EMAIL_PAPEL = "Termo em papel: a pessoa não tinha celular nem e-mail no momento"


def _celular_formatado(numero):
    from .consultas import celular_formatado
    return celular_formatado(numero)


def aviso_codigo_inteiro(texto, destinos):
    from .consultas import aviso_codigo_inteiro as inteiro
    return inteiro(texto, destinos)


class GzRecepcaoContrato(models.AbstractModel):
    _name = "gz.recepcao.contrato"
    _description = "Gestão de Contratos: o Contrato de Dependentes (só pelo servidor)"

    @api.model
    def _gz_convenios(self, unidade):
        """Os convênios do formulário: os da unidade com o autoatendimento ligado (o termo, o plano
        e as mensagens são os do autoatendimento)."""
        return self.env["gz.recepcao.consulta"]._gz_convenios(unidade).filtered("gz_adesao_ativo")

    @api.model
    def _gz_criar(self, ator, convenio_id, cpf, celular, titular, sem_email_motivo, dependentes,
                  fotos, codigo, papel=False):
        """{"ok", "repetido", "erro", "pedido"} — `titular`: os dados do formulário (as chaves de
        `_gz_validar_titular`); `dependentes`: [dict] (as de `_gz_validar`); `fotos`: {campo:
        bytes}. Nada fica pela metade: tudo num savepoint.

        `papel` (FR9): "A pessoa não tem celular e e-mail disponível no momento" — o contrato é
        salvo SEM enviar nada (celular e e-mail opcionais), para imprimir e assinar à mão."""
        Ato = self.env["gz.recepcao.ato"]
        Log = self.env["gz.recepcao.log"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": "Recarregue a página e tente de novo."}
        unidade = ator.unidade
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, "contrato_novo"):
                    return {"ok": True, "repetido": True, "erro": "",
                            "pedido": self._gz_ja_criado(codigo)}
                if Log._gz_contar("contrato_novo") + Log._gz_contar("contrato_negado") \
                        + Log._gz_contar("contrato_papel") >= CONTRATOS_POR_HORA:
                    raise UserError(self.env._(
                        "Muitos contratos enviados nesta hora. Espere um pouco ou fale com o "
                        "gestor."))
                pedido = self._gz_montar(unidade, convenio_id, cpf, celular, titular,
                                         sem_email_motivo, dependentes, fotos, papel=papel)
                self.env.cr.execute("UPDATE gz_recepcao_ato SET pedido_id = %s "
                                    "WHERE usuario_id = %s AND codigo = %s",
                                    (pedido.id, self.env.uid, codigo))
                Log._gz_registrar("contrato_papel" if papel else "contrato_novo",
                                  empresa=unidade, pedido=pedido,
                                  campo="cadastro" if pedido.tipo == "cadastro" else "inclusao")
        except AccessError:
            # R2-B1: a recusa também conta no teto da hora (fora do savepoint: fica gravada).
            Log._gz_registrar("contrato_negado", empresa=unidade)
            return {"ok": False, "repetido": False,
                    "erro": "Não deu para salvar este contrato. Volte para a lista."}
        except (UserError, ValidationError) as erro:
            from .acoes import texto_do_erro
            Log._gz_registrar("contrato_negado", empresa=unidade)
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}
        return {"ok": True, "repetido": False, "erro": "", "pedido": pedido}

    @api.model
    def _gz_ja_criado(self, codigo):
        ato = self.env["gz.recepcao.ato"].sudo().search(
            [("usuario_id", "=", self.env.uid), ("codigo", "=", codigo)], limit=1)
        return ato.pedido_id

    @api.model
    def _gz_montar(self, unidade, convenio_id, cpf, celular, titular, sem_email_motivo,
                   dependentes, fotos, papel=False):
        Adesao = self.env["gz.clinica.adesao"]
        convenio = self._gz_convenios(unidade).filtered(lambda c: c.id == convenio_id)
        if not convenio:
            raise UserError(self.env._("Escolha o convênio."))
        digitos = so_digitos(cpf)
        aberto = Adesao._gz_em_curso(cpf=digitos) if len(digitos) == 11 else Adesao.browse()
        if aberto and aberto.company_id != unidade:
            # R2-B1: nada da outra unidade (nem o número do pedido).
            raise UserError(TEXTO_OUTRA_UNIDADE)
        if aberto:
            raise UserError(self.env._(
                "Já existe um pedido em andamento deste CPF (%s). Abra o pedido pela BUSCAR em vez "
                "de fazer outro.", aberto.name))
        if not isinstance(dependentes, list) or len(dependentes) > MAX_DEPENDENTES:
            raise UserError(self.env._("Informe até %s dependentes.", MAX_DEPENDENTES))
        # R4b: só um titular por UC — no MESMO convênio (D11, onda 1: a regra do núcleo)
        from .editar import TEXTO_UC_OUTRA_FAMILIA
        uc = so_digitos((titular or {}).get("uc") or "")
        if uc and self.env["gz.recepcao.editar"]._gz_uc_ocupada(uc, digitos, convenio=convenio):
            raise UserError(TEXTO_UC_OUTRA_FAMILIA)
        criado = Adesao._gz_pedido_novo(
            digitos, convenio, unidade, valores={"pagina": ORIGEM_PAGINA}, identificada=True,
            celular=celular, autor=self.env.user, sem_celular=papel)
        if criado["erro"]:
            raise UserError(criado["erro"])
        pedido = criado["adesao"].with_env(self.env)
        if not papel or so_digitos(celular):
            self._gz_conferir_celular(pedido, celular, unidade)
        if papel and not sem_email_motivo and not ((titular or {}).get("email") or "").strip():
            sem_email_motivo = TEXTO_SEM_EMAIL_PAPEL
        pedido.write({"gz_rc_preenchido": True, "gz_rc_preenchido_por_id": self.env.uid})
        if pedido.tipo == "cadastro":
            for campo in ("foto_conta", "foto_documento"):
                self._gz_foto(pedido, campo, fotos.get(campo))
            # obra 0811 (N2b): quem digitou é a EQUIPE — a recusa diz o motivo (CANAL_EQUIPE)
            pedido._gz_salvar_titular(titular, documentos_depois=True,
                                      sem_email_motivo=sem_email_motivo or None,
                                      canal=CANAL_EQUIPE)
            if pedido.tipo_documento == "rg":
                self._gz_foto(pedido, "foto_documento_verso", fotos.get("foto_documento_verso"))
        elif not dependentes:
            raise UserError(self.env._(
                "Este CPF já é titular ativo deste convênio: o contrato é de INCLUSÃO. Informe pelo "
                "menos um dependente (os dados do titular ficam os do cadastro)."))
        pessoas = [vals for _dados, vals in pedido._gz_validar_dependentes_do_site(dependentes)]
        pedido._gz_incluir(pessoas)
        if papel:
            # FR9: nada vai para a pessoa — o termo é impresso e assinado à mão no balcão.
            pedido.sudo().message_post(body=self.env._(
                "Contrato salvo para assinatura em papel por %s: a pessoa não tinha celular e "
                "e-mail no momento. Nenhuma mensagem foi enviada.", self.env.user.name),
                subtype_xmlid="mail.mt_note", author_id=self.env.user.partner_id.id)
        elif pedido._gz_termos_a_assinar() and \
                pedido._gz_empresa()._gz_adesao_mensagem("recebido")["ativo"]:
            # O "recebido" (com o link pessoal) que o envio registrou sai já, fora da janela.
            # FW1: é o "Enviar" da recepcionista — envio manual (sai no modo restrito).
            pedido._gz_avisar("recebido", chave="recebido:envio", imediato=True, manual=True)
        self._gz_origem_no_crm(pedido)
        return pedido

    @api.model
    def _gz_conferir_celular(self, pedido, celular, unidade=None):
        """O celular para onde vão o link e o código da assinatura.

        * CPF que já tem cadastro com celular: o digitado tem de ser o do cadastro (a troca de
          celular é o "Atualizar contato", com o documento — PRD §5-J). Cadastro de OUTRA unidade:
          a mensagem genérica, sem o final do celular de lá (R2-B1);
        * R2-M1 (SEG-3): o celular de um usuário interno ou da Gestão de Contratos é recusado —
          senão uma pessoa só preencheria o contrato de um CPF de terceiro, receberia o código no
          próprio celular, assinaria e aprovaria. Obra 0811 (Q3, a regra única do núcleo): o
          celular de OUTRO contato da base segue (casal com o mesmo celular), com o aviso na
          conferência (`_gz_pedido_novo` já o põe no pedido) — e o O8 (`_gz_quem_preencheu_nao_
          aprova`) não deixa quem preencheu aprovar."""
        cadastro = pedido.titular_id or pedido.cadastro_existente_id
        telefone = cadastro.phone if cadastro else ""
        if celular_do_cadastro(telefone):
            if so_digitos(telefone)[-11:] != so_digitos(celular)[-11:]:
                if unidade and not self._gz_cadastro_da_unidade(cadastro, unidade):
                    raise UserError(TEXTO_OUTRA_UNIDADE)
                # V5 (dono: nada mascarado): o celular INTEIRO — `acoes.texto_do_erro` não mascara mais
                # (só a mesma unidade chega aqui; a outra recebe TEXTO_OUTRA_UNIDADE acima)
                raise UserError(self.env._(
                    "Este CPF já tem cadastro com outro celular (%s). Se a pessoa trocou de "
                    "número, atualize o contato antes, com o documento dela (\"Atualizar "
                    "contato\").", telefone.strip()))
            return True
        # a regra única do núcleo (Q3): recusa o da equipe; o compartilhado só avisa
        (cadastro or self.env["res.partner"]).sudo()._gz_celular_conferir(celular)
        return True

    @api.model
    def _gz_donos_do_celular(self, celular):
        """Os contatos ATIVOS da base com este celular (o mesmo número, com ou sem o 9 e o 55) —
        inclusive o de qualquer usuário (interno ou da área)."""
        chave = chave_celular(celular)
        if len(chave) < 12:
            return self.env["res.partner"].browse()
        campos = [c for c in ("phone", "mobile") if c in self.env["res.partner"]._fields
                  and self.env["res.partner"]._fields[c].store]
        ids = set()
        for campo in campos:
            self.env.cr.execute(
                "SELECT id, %s FROM res_partner WHERE active AND %s IS NOT NULL "
                "AND right(regexp_replace(%s, '[^0-9]', '', 'g'), 8) = %%s" % (campo, campo, campo),
                (chave[-8:],))
            ids |= {linha[0] for linha in self.env.cr.fetchall() if chave_celular(linha[1]) == chave}
        usuarios = self.env["res.users"].sudo().with_context(active_test=False).search(
            [("partner_id", "in", list(ids))]) if ids else self.env["res.users"]
        return self.env["res.partner"].sudo().browse(sorted(ids)) | usuarios.partner_id

    @api.model
    def _gz_celular_compartilhado(self, pedido):
        """O celular do pedido também está em OUTRO cadastro — contato ativo ou usuário (obra 0811,
        O8: então quem preencheu não aprova)? O titular e as pessoas do próprio pedido não
        contam."""
        registro = pedido.sudo()
        numero = registro._gz_celular_do_pedido()
        if not numero:
            return False
        proprios = registro.titular_id | registro.cadastro_existente_id \
            | registro.dependente_ids.partner_id
        return bool(self._gz_donos_do_celular(numero) - proprios)

    @api.model
    def _gz_cadastro_da_unidade(self, cadastro, unidade):
        """O cadastro é desta unidade? A empresa do contato, ou um vínculo num convênio dela. O
        contato SEM empresa e sem vínculo em convênio nenhum é da base compartilhada: não é de
        outra unidade (nada de lá a esconder)."""
        if not cadastro or cadastro.company_id == unidade:
            return True
        convenios = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            active_test=False).search([("paciente_id", "=", cadastro.id)]).convenio_id
        if unidade in convenios.convenio_company_id:
            return True
        return not cadastro.company_id and not convenios.convenio_company_id

    @api.model
    def _gz_foto(self, pedido, campo, bruto):
        if not bruto:
            return False
        import base64
        pedido.with_context(**{MARCA_CAPTURA: MARCA}).gz_capturar_foto(
            campo, base64.b64encode(bruto).decode())
        return True

    @api.model
    def _gz_origem_no_crm(self, pedido):
        """D-R2: o lead nasce pelo caminho de sempre; aqui só a origem da recepção. 20/11 (dono):
        "Recepção - Assinatura Presencial" para o pedido em papel (nasceu em papel ou já tem termo
        assinado à mão); senão, "Recepção - Link Assinatura"."""
        papel = pedido.sudo().assinatura_papel or "papel" in (
            pedido.sudo().contrato_id | pedido.sudo().termo_ids).mapped("assinatura_meio")
        origem = self.env.ref("gz_portal_recepcao.utm_origem_recepcao_presencial" if papel
                              else "gz_portal_recepcao.utm_origem_recepcao",
                              raise_if_not_found=False)
        if origem and pedido.lead_id:
            pedido.lead_id.sudo().source_id = origem.id
        return True

    # ── o acompanhamento ("Não chegou? Reenviar") ─────────────────────────
    @api.model
    def _gz_papel_progresso(self, pedido):
        """{"papel_total", "papel_numero", "papel_proximo"} — os termos que o papel assinado vai
        cobrir (um anexo só vale para todos os impressos juntos)."""
        if not pedido._gz_rc_pode_papel():
            return {"papel_total": 0, "papel_numero": 0, "papel_proximo": ""}
        todos = pedido.sudo()._gz_termos().filtered(lambda t: t.estado != "cancelado")
        faltam = pedido.sudo()._gz_termos_a_assinar().sorted("id")
        return {"papel_total": len(todos), "papel_numero": len(todos) - len(faltam) + 1,
                "papel_proximo": ", ".join(faltam.mapped("tipo_id.name"))}

    @api.model
    def _gz_situacao(self, pedido):
        """{"assinou", "conferir", "celular", "primeiro", "fotos_ok", "estado", "codigo"} da tela de
        acompanhamento."""
        from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro
        Consulta = self.env["gz.recepcao.consulta"]
        assinou = not pedido._gz_termos_a_assinar() and bool(
            pedido._gz_termos().filtered(lambda t: t.estado == "assinado"))
        conferir = bool(pedido.filtered_domain(
            Consulta._gz_dominio_aba(pedido.company_id, "conferir")))
        final = so_digitos(pedido._gz_celular_do_pedido())[-4:]
        return {"assinou": assinou, "conferir": conferir,
                # FR9: aguardando o termo assinado em papel (imprimir e anexar)
                "papel": pedido._gz_rc_aguarda_papel(),
                # 13/11: o Plano B (o link não chegou) — imprimir e anexar no pedido pelo celular
                "plano_b": pedido._gz_rc_plano_b(),
                "em_papel": bool(pedido.sudo().assinatura_papel) or any(
                    t.assinatura_meio == "papel" for t in pedido.sudo()._gz_termos()),
                # FR15: o Editar em papel pode ter vários termos (aditivo, inclusão, exclusão):
                # qual é o próximo a anexar e quantos são
                **self._gz_papel_progresso(pedido),
                # FR6: o celular inteiro (a área nunca mascara CPF e celular)
                "celular": _celular_formatado(pedido._gz_celular_do_pedido()),
                "primeiro": primeiro_nome_seguro(pedido.t_nome or pedido.titular_id.name)
                or "A pessoa",
                "fotos_ok": not (pedido.tipo == "cadastro" and pedido._gz_fotos_faltando()),
                "estado": pedido.estado,
                # FW2: o aviso do último código que a pessoa pediu no celular dela (WhatsApp e/ou
                # e-mail). V5 (D-V8): celular e e-mail inteiros, também no aviso gravado antes de 27/10
                "codigo": aviso_codigo_inteiro(pedido.codigo_aviso_equipe,
                                               pedido.sudo().codigo_destinos)}
