import {request} from '../api.js';
import {actionForm} from '../controls.js';
import {el, display} from '../dom.js';
import {dataView, status, titleBlock} from '../widgets.js';

const page = {
  title: '盲试编号试片与揭盲',
  module: '盲试领位',
  caption: '盲试单与编号试片',
  detail: '预测色差接近时，取预测色差上限最低的两档交配色师编号试片。两块读数封存前不显示配比与预测；先封存的读数算数，重试不重复登记。揭盲取实测色差较低者，同分按开单排序。',
  path: '/blind_trials',
  columns: [
    {name: 'code', label: '盲试单号'},
    {name: 'panel', label: '样张'},
    {name: 'revision', label: '边界版次'},
    {name: 'x_mm', label: '坐标 X'},
    {name: 'y_mm', label: '坐标 Y'},
    {name: 'site_key', label: '样张坐标索引'},
    {name: 'colorist', label: '配色师'},
    {name: 'state', label: '盲试状态'},
    {name: 'winner_chip', label: '胜方试片'},
    {name: 'winner_study', label: '胜方签认簿'},
  ],
  chipColumns: [
    {name: 'chip_no', label: '试片编号'},
    {name: 'fraction', label: '调色比例（封存后揭示）'},
    {name: 'pred_mean', label: '预测 ΔE76'},
    {name: 'pred_upper', label: '预测上限'},
    {name: 'observed_de', label: '实测 ΔE76'},
    {name: 'receipt', label: '点测回执'},
  ],
  actions: [
    {
      name: 'open_trial',
      label: '开盲试单（编号试片）',
      path: '/blind_trials/open-trial',
      fields: [
        {name: 'code', label: '盲试单号', kind: 'text', initial: 'BLIND-QA'},
        {name: 'token', label: '拟合凭证', kind: 'token', initial: ''},
        {name: 'colorist', label: '配色师', kind: 'text', initial: '季桥'},
      ],
      help: '取该次计算中预测色差上限最低的两档，随机编为甲、乙试片；该点同时锁定普通领位。',
      roles: ['operator', 'reviewer'],
      success: '已开单',
    },
    {
      name: 'seal_reading',
      label: '封存试片读数',
      path: '/blind_trials/seal-reading',
      fields: [
        {name: 'trial', label: '盲试单号', kind: 'text', initial: 'BLIND-QA'},
        {name: 'chip_no', label: '试片编号', kind: 'text', initial: '甲'},
        {name: 'receipt', label: '点测回执', kind: 'text', initial: 'PROOF-QA21'},
        {name: 'observed_de', label: '实测 ΔE76', kind: 'float', initial: 1.5},
      ],
      help: '同一试片只登记首次封存的读数，重复提交不重复登记；两块齐全后进入待揭盲。',
      roles: ['operator', 'reviewer'],
      success: '已封存',
    },
    {
      name: 'unblind',
      label: '揭盲并签认胜方',
      path: '/blind_trials/unblind',
      fields: [
        {name: 'trial', label: '盲试单号', kind: 'text', initial: 'BLIND-QA'},
        {name: 'study', label: '胜方签认簿号', kind: 'text', initial: 'COLOR-QA'},
      ],
      help: '取实测色差较低的一档生成签认簿，同分按开单排序；胜方签认用于该点领位。',
      roles: ['reviewer'],
      success: '已揭盲',
    },
  ],
};

export const {title} = page;
export const key = 'blind_trials';

export async function render(root, role) {
  const panel = el('section', {class: 'ledger', 'aria-label': page.caption});
  const refresh = async () => {
    try {
      const rows = await request(page.path);
      const blocks = rows.length
        ? rows.flatMap(row => [
            el('article', {class: 'record'},
              el('h3', {}, display(row.code) + ' · ' + display(row.state)),
              el('dl', {}, page.columns.slice(1).flatMap(col => [
                el('dt', {}, col.label), el('dd', {}, display(row[col.name]))])),
              el('h4', {}, '编号试片'),
              dataView(row.chips ?? [], page.chipColumns, 'table')),
          ])
        : [status('暂无盲试单。先用色差计算的拟合凭证开单。')];
      panel.replaceChildren(el('h2', {}, page.caption), ...blocks);
    } catch (error) {
      panel.replaceChildren(status(error.message, 'error'));
    }
  };
  const actions = page.actions.filter(x => x.roles.includes(role));
  root.replaceChildren(titleBlock(page.module, page.title, page.detail),
    el('div', {class: 'work stack'}, panel,
      actions.length ? el('section', {class: 'actions'}, actions.map(x => actionForm(x, refresh))) : null));
  return refresh();
}
