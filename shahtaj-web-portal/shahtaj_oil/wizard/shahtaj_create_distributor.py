# -*- coding: utf-8 -*-
"""Manufacturer wizard: create a distributor company + Dist admin locked to it."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class ShahtajCreateDistributorWizard(models.TransientModel):
    _name = 'shahtaj.create.distributor.wizard'
    _description = 'Create Distributor Company'

    name = fields.Char(
        string='Distributor / Company Name',
        required=True,
        help='Becomes the res.company name for this distributor tenant.',
    )
    code = fields.Char(
        string='Distributor Code',
        help='Optional short code stored on the company (e.g. LHR-01).',
    )
    phone = fields.Char(string='Phone')
    email = fields.Char(string='Email')
    admin_name = fields.Char(
        string='Distributor Admin Name',
        required=True,
        help='Full name of the distributor portal admin user.',
    )
    admin_login = fields.Char(
        string='Admin Login',
        required=True,
        help='Username / phone for the Dist admin login.',
    )
    admin_password = fields.Char(
        string='Admin Password',
        required=True,
    )
    use_custom_frontend = fields.Boolean(
        string='Enable Custom Portal',
        default=True,
        help='Turn on the OWL distributor portal for the new Dist admin.',
    )

    def _shahtaj_assert_can_create_distributor(self):
        user = self.env.user
        if user.has_group('base.group_system') or user.has_group(
            'shahtaj_oil.group_shahtaj_manufacturer'
        ):
            return
        raise AccessError(_(
            'Only Manufacturer or Administrators can create distributors.'
        ))

    @api.constrains('admin_login')
    def _check_admin_login_unique(self):
        Users = self.env['res.users'].sudo()
        for wizard in self:
            if Users.search_count([('login', '=ilike', wizard.admin_login)]):
                raise ValidationError(_(
                    'Login "%s" is already used.', wizard.admin_login,
                ))

    @api.constrains('code')
    def _check_code_unique(self):
        Company = self.env['res.company'].sudo()
        for wizard in self:
            code = (wizard.code or '').strip()
            if not code:
                continue
            if Company.search_count([
                ('shahtaj_distributor_code', '=ilike', code),
            ]):
                raise ValidationError(_(
                    'Distributor code "%s" is already used.', code,
                ))

    def action_create_distributor(self):
        self.ensure_one()
        self._shahtaj_assert_can_create_distributor()

        login = (self.admin_login or '').strip()
        if not login:
            raise UserError(_('Admin login is required.'))
        Users = self.env['res.users'].sudo()
        if Users.search_count([('login', '=ilike', login)]):
            raise UserError(_('Login "%s" is already used.', login))

        # Read HQ defaults with sudo so Manufacturer never hits company ACL gaps.
        source = self.env.company.sudo()
        hq = self.env['res.company']._shahtaj_main_company()
        country = source.country_id or self.env.ref('base.pk', raise_if_not_found=False)
        # Do NOT set country_id on create: Odoo then runs install_l10n_modules(),
        # which flush_all() + transaction.reset() and breaks partner image
        # recomputes (KeyError: res.partner.image_1024). We set country after
        # bootstrap with contexts that skip auto module install.
        company_vals = {
            'name': (self.name or '').strip(),
            'currency_id': source.currency_id.id,
            'phone': (self.phone or '').strip() or False,
            'email': (self.email or '').strip() or False,
            'shahtaj_is_distributor_company': True,
            'shahtaj_distributor_code': (self.code or '').strip() or False,
            'account_use_credit_limit': True,
            # Network brand logo from HQ (Dist name stays local).
            'logo': hq.logo if hq else False,
        }

        Company = self.env['res.company'].with_context(
            chart_template_load=True,
            install_mode=True,
        ).sudo()
        company = Company.create(company_vals)

        if country:
            company.with_context(
                chart_template_load=True,
                install_mode=True,
            ).write({'country_id': country.id})

        # Create Dist admin BEFORE bootstrap so journals/stock are owned by Dist
        # (not Manufacturer). Otherwise Dist login hits Forbidden on create_uid.
        dist_group = self.env.ref('shahtaj_oil.group_shahtaj_distributor')
        admin = Users.with_context(
            no_reset_password=True,
            mail_create_nolog=True,
            mail_notrack=True,
        ).create({
            'name': (self.admin_name or '').strip(),
            'login': login,
            'password': self.admin_password,
            'company_id': company.id,
            'company_ids': [(6, 0, [company.id])],
            'group_ids': [(6, 0, [dist_group.id])],
            'shahtaj_custom_frontend': bool(self.use_custom_frontend),
            'shahtaj_distributor_financial_access': True,
            'tz': 'Asia/Karachi',
            'country_id': country.id if country else False,
        })

        # Keep Dist admin contact company-scoped (own domain).
        if not admin.partner_id.company_id:
            admin.partner_id.sudo().write({'company_id': company.id})

        company.with_user(admin).with_company(company).sudo()._shahtaj_bootstrap_distributor_tenant()

        # Manufacturer users (and creator) can switch into the new Dist company.
        mfg_group = self.env.ref('shahtaj_oil.group_shahtaj_manufacturer')
        manufacturers = Users.search([('group_ids', 'in', mfg_group.id)])
        to_link = (manufacturers | self.env.user).sudo()
        to_link.write({'company_ids': [(4, company.id)]})
        # Refresh current user's company cache for this request.
        self.env.user.sudo().invalidate_recordset(['company_ids', 'company_id'])

        self.env['shahtaj.activity.log'].sudo().log_business(
            operation='distributor.create',
            name='Distributor company created',
            related_record=company,
            message=_(
                'Created distributor %(company)s with admin %(login)s',
                company=company.name,
                login=admin.login,
            ),
        )

        # Return to Dist companies list (not company form) — safer for Manufacturer ACL/session.
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Distributor created'),
                'message': _(
                    '"%(company)s" is ready. Admin login: %(login)s',
                    company=company.name,
                    login=admin.login,
                ),
                'type': 'success',
                'sticky': False,
                'next': self.env['res.company'].action_shahtaj_open_distributor_companies(),
            },
        }
