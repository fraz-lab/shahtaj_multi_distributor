# -*- coding: utf-8 -*-
"""Manufacturer wizard: archive or permanently delete a distributor company."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class ShahtajDeleteDistributorWizard(models.TransientModel):
    _name = 'shahtaj.delete.distributor.wizard'
    _description = 'Delete / Archive Distributor Company'

    company_id = fields.Many2one(
        'res.company',
        string='Distributor Company',
        required=True,
        domain=lambda self: self.env['res.company']._shahtaj_removable_distributor_domain(),
    )
    company_name = fields.Char(related='company_id.name', readonly=True)
    mode = fields.Selection(
        [
            ('archive', 'Archive (recommended)'),
            ('delete', 'Permanently delete'),
        ],
        string='Action',
        required=True,
        default='archive',
    )
    posted_move_count = fields.Integer(compute='_compute_impact', readonly=True)
    user_count = fields.Integer(compute='_compute_impact', readonly=True)
    zone_count = fields.Integer(compute='_compute_impact', readonly=True)
    shop_count = fields.Integer(compute='_compute_impact', readonly=True)
    warning_message = fields.Text(compute='_compute_impact', readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        active_model = self.env.context.get('active_model')
        active_id = self.env.context.get('active_id')
        if active_model == 'res.company' and active_id:
            company = self.env['res.company'].sudo().browse(active_id)
            main = self.env['res.company']._shahtaj_main_company()
            if main and company.id == main.id:
                raise UserError(_(
                    'The main / HQ company cannot be archived or deleted as a distributor.'
                ))
            res['company_id'] = active_id
        return res

    def _shahtaj_assert_can_manage(self):
        user = self.env.user
        if user.has_group('base.group_system') or user.has_group(
            'shahtaj_oil.group_shahtaj_manufacturer'
        ):
            return
        raise AccessError(_(
            'Only Manufacturer or Administrators can archive/delete distributors.'
        ))

    @api.depends('company_id')
    def _compute_impact(self):
        Move = self.env['account.move'].sudo()
        Users = self.env['res.users'].sudo().with_context(active_test=False)
        Zone = self.env['shahtaj.zone'].sudo()
        Partner = self.env['res.partner'].sudo()
        for wiz in self:
            company = wiz.company_id
            if not company:
                wiz.posted_move_count = 0
                wiz.user_count = 0
                wiz.zone_count = 0
                wiz.shop_count = 0
                wiz.warning_message = False
                continue
            posted = Move.search_count([
                ('company_id', '=', company.id),
                ('state', '=', 'posted'),
            ])
            users = Users.search_count([
                '|',
                ('company_id', '=', company.id),
                ('company_ids', 'in', company.id),
            ])
            zones = Zone.search_count([('company_id', '=', company.id)])
            shops = Partner.search_count([
                ('is_shahtaj_shop', '=', True),
                ('company_id', '=', company.id),
            ])
            wiz.posted_move_count = posted
            wiz.user_count = users
            wiz.zone_count = zones
            wiz.shop_count = shops
            lines = [
                _('Users linked: %s') % users,
                _('Zones: %s') % zones,
                _('Shops: %s') % shops,
                _('Posted journal entries: %s') % posted,
            ]
            if posted:
                lines.append(_(
                    'Posted accounting exists — permanent delete will refuse unless '
                    'you archive instead, or clear posted moves first.'
                ))
            wiz.warning_message = '\n'.join(lines)

    def action_confirm(self):
        self.ensure_one()
        self._shahtaj_assert_can_manage()
        company = self.company_id.sudo()
        if not company:
            raise UserError(_('Select a distributor company.'))
        if self.mode == 'archive':
            company._shahtaj_archive_distributor()
            message = _('Distributor "%s" archived.', company.name)
        else:
            name = company.name
            company._shahtaj_delete_distributor()
            message = _('Distributor "%s" permanently deleted.', name)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Distributor'),
                'message': message,
                'type': 'success',
                'sticky': False,
                'next': self.env['res.company'].action_shahtaj_open_distributor_companies(),
            },
        }
