# -*- coding: utf-8 -*-
"""Distributor wizard: create a new order booker login with the booker security group."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ShahtajCreateOrderBookerWizard(models.TransientModel):
    _name = 'shahtaj.create.order.booker.wizard'
    _description = 'Create Order Booker User'

    name = fields.Char(string='Full Name', required=True)
    login = fields.Char(
        string='Login / Phone',
        required=True,
        help='Username for login (phone number or short name).',
    )
    password = fields.Char(string='Password', required=True)
    shahtaj_employee_code = fields.Char(string='Booker Code (optional)')

    @api.constrains('login')
    def _check_login_unique(self):
        Users = self.env['res.users']
        for wizard in self:
            login = Users._shahtaj_normalize_login(wizard.login)
            if login and Users._shahtaj_login_conflict(login):
                raise UserError(_('Login "%s" is already used.', wizard.login))

    def action_create_booker(self):
        self.ensure_one()
        booker_group = self.env.ref('shahtaj_oil.group_shahtaj_order_booker')
        login = self.env['res.users']._shahtaj_normalize_login(self.login)
        if self.env['res.users']._shahtaj_login_conflict(login):
            raise UserError(_('Login "%s" is already used.', self.login))

        company = self.env.company
        if not company.shahtaj_is_distributor_company:
            raise UserError(_(
                'Create order bookers from a distributor company, or use HQ Field Network and pick a distributor.'
            ))
        if not company.active:
            raise UserError(_('This distributor company is archived.'))
        user = self.env['res.users'].sudo().create({
            'name': self.name,
            'login': login,
            'password': self.password,
            'shahtaj_employee_code': self.shahtaj_employee_code,
            'company_id': company.id,
            'company_ids': [(6, 0, [company.id])],
            'group_ids': [(6, 0, [booker_group.id])],
            # Distributor-only options — never apply to order bookers.
            'shahtaj_custom_frontend': False,
            'shahtaj_distributor_financial_access': False,
            'tz': 'Asia/Karachi',
            'country_id': self.env.ref('base.pk').id,
        })
        self.env['shahtaj.activity.log'].log_business(
            operation='order_booker.create',
            name='Order booker created',
            related_record=user,
            message=_('Created order booker %(login)s', login=user.login),
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Order Booker'),
            'res_model': 'res.users',
            'res_id': user.id,
            'view_mode': 'form',
            'target': 'current',
            'views': [
                (self.env.ref('shahtaj_oil.view_shahtaj_order_booker_form').id, 'form'),
            ],
        }
