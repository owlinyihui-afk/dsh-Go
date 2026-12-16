import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show rootBundle;
import 'package:path_provider/path_provider.dart';
import 'package:sqlite3/sqlite3.dart' as sql;

/// 超市助手：商品库与报单库，本地 SQLite 存储，App 自己渲染，不走插件 JSON 面板。
/// 首次打开时把内置的 CSV 数据导入数据库。
class SuperPage extends StatefulWidget {
  const SuperPage({super.key});

  @override
  State<SuperPage> createState() => _SuperPageState();
}

class _SuperPageState extends State<SuperPage> {
  sql.Database? _db;
  bool _loading = true;
  String? _error;
  String _query = '';
  List<Map<String, Object?>> _products = [];
  List<Map<String, Object?>> _orders = [];

  @override
  void initState() {
    super.initState();
    unawaited(_open());
  }

  @override
  void dispose() {
    _db?.dispose();
    super.dispose();
  }

  Future<void> _open() async {
    try {
      final dir = await getApplicationSupportDirectory();
      final db = sql.sqlite3.open('${dir.path}/supermercado.db');
      _createTables(db);
      await _importOnce(db);
      _db = db;
      _reload();
      if (mounted) setState(() => _loading = false);
    } catch (e) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = '$e';
        });
      }
    }
  }

  void _createTables(sql.Database db) {
    db.execute('''
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  barcode TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  name_es TEXT NOT NULL DEFAULT '',
  brand TEXT NOT NULL DEFAULT '',
  spec TEXT NOT NULL DEFAULT '',
  unit TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  supplier_code TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '',
  price REAL NOT NULL DEFAULT 0
)''');
    db.execute('''
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  number TEXT NOT NULL UNIQUE,
  date TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  supplier_id TEXT NOT NULL DEFAULT '',
  doc_kind TEXT NOT NULL DEFAULT '',
  record TEXT NOT NULL DEFAULT ''
)''');
    db.execute('''
CREATE TABLE IF NOT EXISTS order_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL,
  code TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  name_es TEXT NOT NULL DEFAULT '',
  qty REAL NOT NULL DEFAULT 0,
  cost REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0,
  category TEXT NOT NULL DEFAULT ''
)''');
    db.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)');
  }

  Future<void> _importOnce(sql.Database db) async {
    if (db.select("SELECT value FROM meta WHERE key = 'imported'").isNotEmpty) return;
    final productsText = await rootBundle.loadString('assets/supermercado/products.csv');
    final historyText = await rootBundle.loadString('assets/supermercado/historico.csv');
    db.execute('BEGIN');
    try {
      final p = _parseCsv(productsText);
      for (var i = 1; i < p.length; i++) {
        final r = p[i];
        if (r.length < 11 || r[1].trim().isEmpty) continue;
        db.execute(
          'INSERT INTO products (barcode, name, name_es, brand, spec, unit, supplier, supplier_code, category, price) '
          'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
          [
            r[0].trim(),
            r[1].trim(),
            r[2].trim(),
            r[3].trim(),
            r[4].trim(),
            r[6].trim(),
            r[7].trim(),
            r[8].trim(),
            r[9].trim(),
            _num(r[10]),
          ],
        );
      }
      final h = _parseCsv(historyText);
      for (var i = 1; i < h.length; i++) {
        final r = h[i];
        if (r.length < 14 || r[1].trim().isEmpty) continue;
        final number = r[1].trim();
        db.execute(
          'INSERT OR IGNORE INTO orders (number, date, supplier, supplier_id, doc_kind, record) VALUES (?, ?, ?, ?, ?, ?)',
          [number, r[0].trim(), r[2].trim(), r[3].trim(), r[4].trim(), r[13].trim()],
        );
        final order = db.select('SELECT id FROM orders WHERE number = ?', [number]);
        if (order.isEmpty) continue;
        final orderId = order.first['id'];
        db.execute(
          'INSERT INTO order_items (order_id, code, name, name_es, qty, cost, price, category) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
          [orderId, r[5].trim(), r[6].trim(), r[7].trim(), _num(r[8]), _num(r[9]), _num(r[10]), r[11].trim()],
        );
      }
      db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('imported', '1')");
      db.execute('COMMIT');
    } catch (_) {
      db.execute('ROLLBACK');
      rethrow;
    }
  }

  static double _num(String s) {
    final t = s.trim().replaceAll(',', '');
    return double.tryParse(t) ?? 0;
  }

  /// 支持引号与转义引号的简单 CSV 解析（字段里可能含逗号）。
  static List<List<String>> _parseCsv(String text) {
    final rows = <List<String>>[];
    var row = <String>[];
    final cell = StringBuffer();
    var quoted = false;
    for (var i = 0; i < text.length; i++) {
      final c = text[i];
      if (quoted) {
        if (c == '"') {
          if (i + 1 < text.length && text[i + 1] == '"') {
            cell.write('"');
            i++;
          } else {
            quoted = false;
          }
        } else {
          cell.write(c);
        }
      } else if (c == '"') {
        quoted = true;
      } else if (c == ',') {
        row.add(cell.toString());
        cell.clear();
      } else if (c == '\n') {
        row.add(cell.toString());
        cell.clear();
        rows.add(row);
        row = <String>[];
      } else if (c != '\r') {
        cell.write(c);
      }
    }
    if (cell.isNotEmpty || row.isNotEmpty) {
      row.add(cell.toString());
      rows.add(row);
    }
    return rows;
  }

  void _reload() {
    final db = _db;
    if (db == null) return;
    final q = _query.trim();
    final products = q.isEmpty
        ? db.select('SELECT * FROM products ORDER BY id DESC LIMIT 300')
        : db.select(
            'SELECT * FROM products WHERE name LIKE ? OR name_es LIKE ? OR supplier_code LIKE ? OR barcode LIKE ? '
            'ORDER BY id DESC LIMIT 300',
            ['%$q%', '%$q%', '%$q%', '%$q%'],
          );
    final orders = db.select('''
SELECT o.*,
  (SELECT COUNT(*) FROM order_items i WHERE i.order_id = o.id) AS item_count,
  (SELECT COALESCE(SUM(i.qty * i.cost), 0) FROM order_items i WHERE i.order_id = o.id) AS total
FROM orders o ORDER BY o.id DESC LIMIT 100''');
    setState(() {
      _products = [for (final r in products) Map<String, Object?>.from(r)];
      _orders = [for (final r in orders) Map<String, Object?>.from(r)];
    });
  }

  @override
  Widget build(BuildContext context) {
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: const Text('超市助手'),
          bottom: const TabBar(
            tabs: [Tab(text: '商品库'), Tab(text: '报单库')],
          ),
          actions: [
            IconButton(
              tooltip: '新建商品',
              onPressed: _loading || _error != null ? null : _addProduct,
              icon: const Icon(Icons.add),
            ),
          ],
        ),
        body: _loading
            ? const Center(child: CircularProgressIndicator())
            : _error != null
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Text('打开本地数据库失败：$_error'),
                    ),
                  )
                : TabBarView(
                    children: [_productsTab(), _ordersTab()],
                  ),
      ),
    );
  }

  Widget _productsTab() {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
          child: TextField(
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.search),
              hintText: '搜中文名、西语名、编码或条码',
              isDense: true,
              border: OutlineInputBorder(),
            ),
            onChanged: (v) {
              _query = v;
              _reload();
            },
          ),
        ),
        Expanded(
          child: _products.isEmpty
              ? const Center(child: Text('商品库是空的'))
              : ListView.separated(
                  itemCount: _products.length,
                  separatorBuilder: (_, __) => const Divider(height: 1),
                  itemBuilder: (context, index) {
                    final p = _products[index];
                    final spec = _str(p['spec']);
                    final supplier = _str(p['supplier']);
                    final code = _str(p['supplier_code']);
                    final sub = [spec, supplier, code].where((s) => s.isNotEmpty).join(' · ');
                    final price = (p['price'] as num?) ?? 0;
                    return ListTile(
                      title: Text(_str(p['name'])),
                      subtitle: Text([_str(p['name_es']), sub].where((s) => s.isNotEmpty).join('\n')),
                      isThreeLine: sub.isNotEmpty && _str(p['name_es']).isNotEmpty,
                      trailing: Text(price > 0 ? price.toStringAsFixed(0) : '—'),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _ordersTab() {
    if (_orders.isEmpty) return const Center(child: Text('还没有报单记录'));
    return ListView.separated(
      itemCount: _orders.length,
      separatorBuilder: (_, __) => const Divider(height: 1),
      itemBuilder: (context, index) {
        final o = _orders[index];
        final count = o['item_count'] ?? 0;
        final total = (o['total'] as num?) ?? 0;
        return ListTile(
          title: Text('#${_str(o['number'])}'),
          subtitle: Text('${_str(o['date'])} · ${_str(o['supplier'])}\n$count 项 · 成本合计 ${total.toStringAsFixed(0)}'),
          isThreeLine: true,
          trailing: const Icon(Icons.chevron_right),
          onTap: () {
            final db = _db;
            if (db == null) return;
            Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => _OrderDetailPage(
                  db: db,
                  number: _str(o['number']),
                  supplier: _str(o['supplier']),
                ),
              ),
            );
          },
        );
      },
    );
  }

  Future<void> _addProduct() async {
    final labels = ['中文名', '西语名', '规格', '供应商', '供应商编码', '建议售价'];
    final controllers = [for (var i = 0; i < labels.length; i++) TextEditingController()];
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('新建商品'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (var i = 0; i < labels.length; i++)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: TextField(
                    controller: controllers[i],
                    decoration: InputDecoration(labelText: labels[i], border: const OutlineInputBorder()),
                  ),
                ),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('取消')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('保存')),
        ],
      ),
    );
    if (ok != true) {
      for (final c in controllers) {
        c.dispose();
      }
      return;
    }
    final db = _db;
    final name = controllers[0].text.trim();
    if (db == null || name.isEmpty) {
      for (final c in controllers) {
        c.dispose();
      }
      return;
    }
    db.execute(
      'INSERT INTO products (name, name_es, spec, supplier, supplier_code, price) VALUES (?, ?, ?, ?, ?, ?)',
      [
        name,
        controllers[1].text.trim(),
        controllers[2].text.trim(),
        controllers[3].text.trim(),
        controllers[4].text.trim(),
        _num(controllers[5].text),
      ],
    );
    for (final c in controllers) {
      c.dispose();
    }
    _reload();
  }

  static String _str(Object? v) => v == null ? '' : v.toString();
}

class _OrderDetailPage extends StatefulWidget {
  const _OrderDetailPage({required this.db, required this.number, required this.supplier});

  final sql.Database db;
  final String number;
  final String supplier;

  @override
  State<_OrderDetailPage> createState() => _OrderDetailPageState();
}

class _OrderDetailPageState extends State<_OrderDetailPage> {
  List<Map<String, Object?>> _items = [];

  @override
  void initState() {
    super.initState();
    final order = widget.db.select('SELECT id FROM orders WHERE number = ?', [widget.number]);
    if (order.isNotEmpty) {
      final id = order.first['id'];
      final rows = widget.db.select('SELECT * FROM order_items WHERE order_id = ? ORDER BY id', [id]);
      _items = [for (final r in rows) Map<String, Object?>.from(r)];
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('#${widget.number}')),
      body: ListView.separated(
        itemCount: _items.length,
        separatorBuilder: (_, __) => const Divider(height: 1),
        itemBuilder: (context, index) {
          final it = _items[index];
          final qty = (it['qty'] as num?) ?? 0;
          final cost = (it['cost'] as num?) ?? 0;
          final price = (it['price'] as num?) ?? 0;
          return ListTile(
            title: Text((it['name'] as String?) ?? ''),
            subtitle: Text('${(it['name_es'] as String?) ?? ''}\n数量 $qty · 成本 $cost · 售价 $price'),
            isThreeLine: true,
            trailing: Text((qty * cost).toStringAsFixed(0)),
          );
        },
      ),
    );
  }
}
