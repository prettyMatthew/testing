from flask import Flask, request, redirect, url_for, session, render_template_string, flash
import sqlite3
from contextlib import closing
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")
DB_PATH = "school_store.db"

ORDER_STATUSES = ["접수", "준비중", "배달중", "완료", "취소"]


def now():
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(get_db()) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','user')),
                balance INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                price INTEGER NOT NULL CHECK(price >= 0),
                image_url TEXT,
                stock_qty INTEGER NOT NULL DEFAULT 0 CHECK(stock_qty >= 0),
                is_sold_out INTEGER NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 1,
                description TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                total_price INTEGER NOT NULL CHECK(total_price >= 0),
                note TEXT,
                status TEXT NOT NULL DEFAULT '접수',
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                unit_price INTEGER NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                line_total INTEGER NOT NULL,
                FOREIGN KEY(order_id) REFERENCES orders(id),
                FOREIGN KEY(product_id) REFERENCES products(id)
            );

            CREATE TABLE IF NOT EXISTS credit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('charge','order','refund')),
                memo TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            """
        )
        conn.commit()

        # Seed admin
        admin = conn.execute("SELECT * FROM users WHERE username = ?", ("admin",)).fetchone()
        if not admin:
            conn.execute(
                "INSERT INTO users (username, password_hash, role, balance, created_at) VALUES (?, ?, 'admin', 0, ?)",
                ("admin", generate_password_hash("1234"), now()),
            )
            conn.commit()

        # Backfill columns if an older DB already exists
        existing_columns = [row[1] for row in conn.execute("PRAGMA table_info(products)").fetchall()]
        if "stock_qty" not in existing_columns:
            conn.execute("ALTER TABLE products ADD COLUMN stock_qty INTEGER NOT NULL DEFAULT 0")
        if "is_sold_out" not in existing_columns:
            conn.execute("ALTER TABLE products ADD COLUMN is_sold_out INTEGER NOT NULL DEFAULT 0")
        if "description" not in existing_columns:
            conn.execute("ALTER TABLE products ADD COLUMN description TEXT")
        conn.commit()

        # Seed sample products if empty
        product_count = conn.execute("SELECT COUNT(*) AS cnt FROM products").fetchone()["cnt"]
        if product_count == 0:
            sample_products = [
                ("새우깡", 2, "https://via.placeholder.com/300x180?text=%EC%83%88%EC%9A%B0%EA%B9%A1", 20, 0, 1, "과자", now()),
                ("콜라", 2, "https://via.placeholder.com/300x180?text=%EC%BD%9C%EB%9D%BC", 15, 0, 1, "음료", now()),
                ("초코우유", 3, "https://via.placeholder.com/300x180?text=%EC%B4%88%EC%BD%94%EC%9A%B0%EC%9C%A0", 10, 0, 1, "우유", now()),
                ("삼각김밥", 4, "https://via.placeholder.com/300x180?text=%EC%82%BC%EA%B0%81%EA%B9%80%EB%B0%A5", 8, 0, 1, "간편식", now()),
            ]
            conn.executemany(
                "INSERT INTO products (name, price, image_url, stock_qty, is_sold_out, is_active, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                sample_products,
            )
            conn.commit()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    with closing(get_db()) as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def require_admin():
    user = current_user()
    return user is not None and user["role"] == "admin"


def cart_get():
    return session.get("cart", {})


def cart_save(cart):
    session["cart"] = cart
    session.modified = True


def cart_clear():
    session["cart"] = {}
    session.modified = True


def product_status_text(product):
    if not product["is_active"]:
        return "숨김"
    if product["is_sold_out"] or product["stock_qty"] <= 0:
        return "품절"
    if product["stock_qty"] <= 3:
        return f"재고 적음 ({product['stock_qty']}개)"
    return f"판매중 ({product['stock_qty']}개 남음)"


def render_page(title, body):
    return render_template_string(BASE_HTML, title=title, body=body, user=current_user())


BASE_HTML = """
<!doctype html>
<html lang='ko'>
<head>
  <meta charset='utf-8'>
  <meta name='viewport' content='width=device-width, initial-scale=1'>
  <title>{{ title }}</title>
  <style>
    * { box-sizing: border-box; }
    body { font-family: Arial, sans-serif; background:#f3f4f6; margin:0; color:#111827; }
    header { background:#111827; color:#fff; padding:16px 22px; }
    .topbar { display:flex; justify-content:space-between; align-items:center; gap:16px; flex-wrap:wrap; }
    .topbar a { color:#fff; text-decoration:none; margin-left:12px; }
    .container { max-width:1280px; margin:24px auto; padding:0 16px; }
    .card { background:#fff; border-radius:18px; padding:20px; box-shadow:0 4px 16px rgba(0,0,0,.06); margin-bottom:18px; }
    .grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(250px,1fr)); gap:16px; }
    .products-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(220px,1fr)); gap:16px; }
    .product-card { background:#fff; border-radius:18px; overflow:hidden; box-shadow:0 4px 16px rgba(0,0,0,.06); display:flex; flex-direction:column; }
    .product-image { width:100%; height:170px; object-fit:cover; display:block; background:#e5e7eb; }
    .product-body { padding:14px; display:flex; flex-direction:column; gap:8px; }
    .product-title { font-size:18px; font-weight:700; }
    .product-sub, .muted { color:#6b7280; font-size:14px; }
    .qty-line { margin:4px 0; }
    h1,h2,h3 { margin-top:0; }
    input, textarea, button, select { width:100%; padding:10px 12px; margin-top:8px; margin-bottom:12px; border:1px solid #d1d5db; border-radius:10px; font-size:14px; }
    button { background:#111827; color:#fff; border:none; cursor:pointer; }
    button:hover { opacity:.95; }
    button.secondary { background:#4b5563; }
    button.danger { background:#b91c1c; }
    button.warn { background:#92400e; }
    button.success { background:#166534; }
    table { width:100%; border-collapse:collapse; }
    th, td { border-bottom:1px solid #e5e7eb; padding:10px 8px; text-align:left; vertical-align:top; }
    .flash { padding:12px 14px; border-radius:12px; margin-bottom:12px; }
    .success { background:#dcfce7; color:#166534; }
    .error { background:#fee2e2; color:#991b1b; }
    .stat { font-size:28px; font-weight:800; }
    .total-box { margin-top:14px; font-size:18px; }
    .row { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
    .row-3 { display:grid; grid-template-columns:1fr 1fr 1fr; gap:12px; }
    .badge { display:inline-block; padding:4px 8px; border-radius:999px; background:#e5e7eb; font-size:12px; }
    .badge.red { background:#fee2e2; color:#991b1b; }
    .badge.green { background:#dcfce7; color:#166534; }
    .badge.yellow { background:#fef3c7; color:#92400e; }
    .inline-form { display:inline-block; margin-right:6px; vertical-align:middle; }
    .inline-form button, .inline-form select, .inline-form input { width:auto; margin:0; }
    .actions-wrap { display:flex; flex-wrap:wrap; gap:6px; }
    @media (max-width:860px) { .row, .row-3 { grid-template-columns:1fr; } }
  </style>
</head>
<body>
<header>
  <div class='topbar'>
    <div><strong>School Snack Kiosk</strong></div>
    <nav>
      {% if user %}
        <span>{{ user['username'] }} ({{ user['role'] }})</span>
        <a href='{{ url_for("dashboard") }}'>대시보드</a>
        {% if user['role'] == 'user' %}
          <a href='{{ url_for("shop") }}'>주문하기</a>
        {% endif %}
        <a href='{{ url_for("logout") }}'>로그아웃</a>
      {% else %}
        <a href='{{ url_for("login") }}'>로그인</a>
        <a href='{{ url_for("register") }}'>회원가입</a>
      {% endif %}
    </nav>
  </div>
</header>
<div class='container'>
  {% with messages = get_flashed_messages(with_categories=true) %}
    {% if messages %}
      {% for category, message in messages %}
        <div class='flash {{ category }}'>{{ message }}</div>
      {% endfor %}
    {% endif %}
  {% endwith %}
  {{ body|safe }}
</div>
</body>
</html>
"""


@app.route('/')
def home():
    user = current_user()
    if user:
        return redirect(url_for('dashboard'))
    body = """
    <div class='card'>
      <h1>학교 매점 배달 웹앱</h1>
      <p>학생은 상품을 장바구니에 담아 주문하고, 주문 시 크레딧이 자동 차감됩니다.</p>
      <p class='muted'>관리자 기본 계정: admin / 1234</p>
      <a href='/login'><button>로그인</button></a>
    </div>
    """
    return render_page('홈', body)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if not username or not password:
            flash('아이디와 비밀번호를 입력해 주세요.', 'error')
            return redirect(url_for('register'))
        if username.lower() == 'admin':
            flash('admin 계정명은 사용할 수 없습니다.', 'error')
            return redirect(url_for('register'))
        with closing(get_db()) as conn:
            exists = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
            if exists:
                flash('이미 존재하는 아이디입니다.', 'error')
                return redirect(url_for('register'))
            conn.execute(
                'INSERT INTO users (username, password_hash, role, balance, created_at) VALUES (?, ?, \'user\', 0, ?)',
                (username, generate_password_hash(password), now())
            )
            conn.commit()
        flash('회원가입이 완료되었습니다.', 'success')
        return redirect(url_for('login'))

    body = """
    <div class='card' style='max-width:480px;margin:auto;'>
      <h2>회원가입</h2>
      <form method='post'>
        <label>아이디</label>
        <input name='username' placeholder='예: 2-3김민수'>
        <label>비밀번호</label>
        <input type='password' name='password'>
        <button type='submit'>가입하기</button>
      </form>
    </div>
    """
    return render_page('회원가입', body)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        with closing(get_db()) as conn:
            user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            flash('로그인되었습니다.', 'success')
            return redirect(url_for('dashboard'))
        flash('로그인 정보가 올바르지 않습니다.', 'error')
        return redirect(url_for('login'))

    body = """
    <div class='card' style='max-width:480px;margin:auto;'>
      <h2>로그인</h2>
      <form method='post'>
        <label>아이디</label>
        <input name='username'>
        <label>비밀번호</label>
        <input type='password' name='password'>
        <button type='submit'>로그인</button>
      </form>
      <p class='muted'>관리자: admin / 1234</p>
    </div>
    """
    return render_page('로그인', body)


@app.route('/logout')
def logout():
    session.clear()
    flash('로그아웃되었습니다.', 'success')
    return redirect(url_for('login'))


@app.route('/dashboard')
def dashboard():
    user = current_user()
    if not user:
        return redirect(url_for('login'))
    return admin_dashboard() if user['role'] == 'admin' else user_dashboard()


def user_dashboard():
    user = current_user()
    with closing(get_db()) as conn:
        orders = conn.execute(
            'SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 20',
            (user['id'],)
        ).fetchall()
        logs = conn.execute(
            'SELECT * FROM credit_logs WHERE user_id = ? ORDER BY id DESC LIMIT 20',
            (user['id'],)
        ).fetchall()

    order_rows = ''.join(
        f"<tr><td>{o['id']}</td><td>{o['created_at']}</td><td>{o['total_price']}</td><td><span class='badge'>{o['status']}</span></td><td>{o['note'] or '-'}</td></tr>"
        for o in orders
    ) or "<tr><td colspan='5'>주문 내역이 없습니다.</td></tr>"

    log_rows = ''.join(
        f"<tr><td>{l['created_at']}</td><td>{l['kind']}</td><td>{l['amount']}</td><td>{l['memo'] or '-'}</td></tr>"
        for l in logs
    ) or "<tr><td colspan='4'>크레딧 내역이 없습니다.</td></tr>"

    body = f"""
    <div class='grid'>
      <div class='card'>
        <h2>내 계정</h2>
        <div class='stat'>{user['username']}</div>
      </div>
      <div class='card'>
        <h2>보유 크레딧</h2>
        <div class='stat'>{user['balance']}</div>
        <div class='muted'>입금 확인 후 관리자가 수동 충전합니다.</div>
      </div>
    </div>
    <div class='card'>
      <h2>주문 바로가기</h2>
      <a href='/shop'><button>상품 보러 가기</button></a>
    </div>
    <div class='card'>
      <h2>내 주문 내역</h2>
      <table>
        <thead><tr><th>주문번호</th><th>시간</th><th>총액</th><th>상태</th><th>요청사항</th></tr></thead>
        <tbody>{order_rows}</tbody>
      </table>
    </div>
    <div class='card'>
      <h2>내 크레딧 내역</h2>
      <table>
        <thead><tr><th>시간</th><th>구분</th><th>금액</th><th>메모</th></tr></thead>
        <tbody>{log_rows}</tbody>
      </table>
    </div>
    """
    return render_page('사용자 대시보드', body)


def admin_dashboard():
    edit_id = request.args.get('edit', type=int)
    with closing(get_db()) as conn:
        users = conn.execute("SELECT * FROM users WHERE role='user' ORDER BY username ASC").fetchall()
        products = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
        orders = conn.execute(
            "SELECT o.*, u.username FROM orders o JOIN users u ON u.id = o.user_id ORDER BY o.id DESC LIMIT 50"
        ).fetchall()
        edit_product = None
        if edit_id:
            edit_product = conn.execute("SELECT * FROM products WHERE id = ?", (edit_id,)).fetchone()

    user_rows = ''.join(
        f"<tr><td>{u['username']}</td><td>{u['balance']}</td><td>{u['created_at']}</td></tr>" for u in users
    ) or "<tr><td colspan='3'>사용자가 없습니다.</td></tr>"

    product_rows = []
    for p in products:
        status_text = product_status_text(p)
        product_rows.append(
            f"<tr>"
            f"<td>{p['id']}</td>"
            f"<td>{p['name']}</td>"
            f"<td>{p['price']}</td>"
            f"<td>{p['stock_qty']}</td>"
            f"<td>{status_text}</td>"
            f"<td>{'노출중' if p['is_active'] else '숨김'}</td>"
            f"<td><div class='actions-wrap'>"
            f"<a href='/dashboard?edit={p['id']}'><button type='button' class='secondary'>수정</button></a>"
            f"<form method='post' action='/admin/product/toggle-soldout' class='inline-form'>"
            f"<input type='hidden' name='product_id' value='{p['id']}'>"
            f"<button type='submit' class='warn'>{'품절해제' if p['is_sold_out'] else '품절처리'}</button>"
            f"</form>"
            f"<form method='post' action='/admin/product/toggle-active' class='inline-form'>"
            f"<input type='hidden' name='product_id' value='{p['id']}'>"
            f"<button type='submit'>{'숨기기' if p['is_active'] else '노출하기'}</button>"
            f"</form>"
            f"<form method='post' action='/admin/product/delete' class='inline-form' onsubmit=\"return confirm('정말 삭제하시겠습니까?');\">"
            f"<input type='hidden' name='product_id' value='{p['id']}'>"
            f"<button type='submit' class='danger'>삭제</button>"
            f"</form>"
            f"</div></td>"
            f"</tr>"
        )
    product_rows_html = ''.join(product_rows) or "<tr><td colspan='7'>상품이 없습니다.</td></tr>"

    order_rows = ''.join(
        f"<tr><td>{o['id']}</td><td>{o['username']}</td><td>{o['total_price']}</td><td>{o['note'] or '-'}</td><td>{o['created_at']}</td><td>{o['status']}</td><td>"
        f"<form method='post' action='/admin/order-status'>"
        f"<input type='hidden' name='order_id' value='{o['id']}'>"
        f"<select name='status'>"
        + ''.join([f"<option value='{status}' {'selected' if o['status']==status else ''}>{status}</option>" for status in ORDER_STATUSES]) +
        f"</select><button type='submit'>변경</button></form></td></tr>"
        for o in orders
    ) or "<tr><td colspan='7'>주문이 없습니다.</td></tr>"

    if edit_product:
        product_form_title = f"상품 수정 #{edit_product['id']}"
        product_form_action = "/admin/product/update"
        hidden_id = f"<input type='hidden' name='product_id' value='{edit_product['id']}'>"
        name_val = edit_product['name']
        price_val = edit_product['price']
        image_val = edit_product['image_url'] or ''
        stock_val = edit_product['stock_qty']
        desc_val = edit_product['description'] or ''
        submit_text = "상품 수정 저장"
    else:
        product_form_title = "상품 등록"
        product_form_action = "/admin/product/add"
        hidden_id = ""
        name_val = ""
        price_val = ""
        image_val = ""
        stock_val = 0
        desc_val = ""
        submit_text = "상품 추가"

    body = f"""
    <div class='grid'>
      <div class='card'><h2>관리자</h2><div class='stat'>admin</div></div>
      <div class='card'><h2>일반 사용자 수</h2><div class='stat'>{len(users)}</div></div>
      <div class='card'><h2>등록 상품 수</h2><div class='stat'>{len(products)}</div></div>
    </div>

    <div class='card'>
      <h2>사용자 크레딧 충전</h2>
      <form method='post' action='/admin/charge'>
        <div class='row'>
          <div>
            <label>사용자</label>
            <select name='user_id' required>
              <option value=''>선택하세요</option>
              {''.join([f"<option value='{u['id']}'>{u['username']} (현재 {u['balance']})</option>" for u in users])}
            </select>
          </div>
          <div>
            <label>충전 크레딧</label>
            <input type='number' min='1' name='amount' required>
          </div>
        </div>
        <label>메모</label>
        <input name='memo' placeholder='예: 계좌이체 확인 완료'>
        <button type='submit' class='success'>충전하기</button>
      </form>
    </div>

    <div class='card'>
      <h2>{product_form_title}</h2>
      <form method='post' action='{product_form_action}'>
        {hidden_id}
        <div class='row'>
          <div><label>상품명</label><input name='name' value='{name_val}' required></div>
          <div><label>가격(크레딧)</label><input type='number' min='0' name='price' value='{price_val}' required></div>
        </div>
        <div class='row'>
          <div><label>이미지 URL</label><input name='image_url' value='{image_val}' placeholder='없으면 비워두기'></div>
          <div><label>재고 수량</label><input type='number' min='0' name='stock_qty' value='{stock_val}' required></div>
        </div>
        <label>설명</label>
        <textarea name='description' rows='3' placeholder='예: 차갑게 제공'>{desc_val}</textarea>
        <button type='submit'>{submit_text}</button>
      </form>
      {'<a href="/dashboard"><button type="button" class="secondary">수정 취소</button></a>' if edit_product else ''}
    </div>

    <div class='card'>
      <h2>사용자 목록</h2>
      <table>
        <thead><tr><th>아이디</th><th>잔액</th><th>가입일</th></tr></thead>
        <tbody>{user_rows}</tbody>
      </table>
    </div>

    <div class='card'>
      <h2>상품 관리</h2>
      <table>
        <thead><tr><th>ID</th><th>상품명</th><th>가격</th><th>재고</th><th>상태</th><th>노출</th><th>관리</th></tr></thead>
        <tbody>{product_rows_html}</tbody>
      </table>
    </div>

    <div class='card'>
      <h2>주문 관리</h2>
      <table>
        <thead><tr><th>주문번호</th><th>주문자</th><th>총액</th><th>요청사항</th><th>시간</th><th>현재상태</th><th>변경</th></tr></thead>
        <tbody>{order_rows}</tbody>
      </table>
    </div>
    """
    return render_page('관리자 대시보드', body)


@app.route('/shop')
def shop():
    user = current_user()
    if not user or user['role'] != 'user':
        return redirect(url_for('login'))

    with closing(get_db()) as conn:
        products = conn.execute("SELECT * FROM products WHERE is_active = 1 ORDER BY id DESC").fetchall()

    cart = cart_get()
    cards = []
    for p in products:
        pid = str(p['id'])
        qty = cart.get(pid, 0)
        status_text = product_status_text(p)
        image = p['image_url'] or 'https://via.placeholder.com/300x180?text=No+Image'
        sold_out = p['is_sold_out'] or p['stock_qty'] <= 0
        badge_class = 'red' if sold_out else ('yellow' if p['stock_qty'] <= 3 else 'green')
        button_html = "<button type='button' class='secondary' disabled>품절</button>" if sold_out else f"<form method='post' action='/cart/add'><input type='hidden' name='product_id' value='{p['id']}'><button type='submit'>장바구니 담기</button></form>"
        desc = p['description'] or '-'
        cards.append(
            f"<div class='product-card'>"
            f"<img src='{image}' alt='{p['name']}' class='product-image'>"
            f"<div class='product-body'>"
            f"<div class='product-title'>{p['name']}</div>"
            f"<div class='product-sub'>{p['price']} 크레딧</div>"
            f"<div><span class='badge {badge_class}'>{status_text}</span></div>"
            f"<div class='muted'>설명: {desc}</div>"
            f"<div class='qty-line'>장바구니 수량: <strong>{qty}</strong></div>"
            f"{button_html}"
            f"</div></div>"
        )
    products_html = ''.join(cards) or "<p>등록된 상품이 없습니다.</p>"

    cart_html, total = cart_summary_html()

    body = f"""
    <div class='grid'>
      <div class='card'><h2>내 크레딧</h2><div class='stat'>{user['balance']}</div></div>
      <div class='card'><h2>장바구니 총합</h2><div class='stat'>{total}</div></div>
    </div>

    <div class='card'>
      <h2>상품 선택</h2>
      <div class='products-grid'>{products_html}</div>
    </div>

    <div class='card'>
      <h2>장바구니</h2>
      {cart_html}
      <form method='post' action='/order/create'>
        <label>요청사항</label>
        <textarea name='note' rows='4' placeholder='예: 2학년 3반 문 앞에 와주세요'></textarea>
        <button type='submit'>주문하기 (자동 차감)</button>
      </form>
      <form method='post' action='/cart/clear'>
        <button type='submit' class='secondary'>장바구니 비우기</button>
      </form>
    </div>
    """
    return render_page('주문하기', body)


def cart_summary_html():
    cart = cart_get()
    if not cart:
        return "<p class='muted'>장바구니가 비어 있습니다.</p>", 0

    ids = [int(pid) for pid, qty in cart.items() if qty > 0]
    if not ids:
        return "<p class='muted'>장바구니가 비어 있습니다.</p>", 0

    with closing(get_db()) as conn:
        marks = ','.join('?' for _ in ids)
        products = conn.execute(f"SELECT * FROM products WHERE id IN ({marks})", ids).fetchall()

    product_map = {str(p['id']): p for p in products}
    rows = []
    total = 0
    for pid, qty in cart.items():
        if qty <= 0 or pid not in product_map:
            continue
        p = product_map[pid]
        line_total = p['price'] * qty
        total += line_total
        rows.append(
            f"<tr><td>{p['name']}</td><td>{p['price']}</td><td>{qty}</td><td>{line_total}</td><td>"
            f"<form method='post' action='/cart/decrease' class='inline-form'><input type='hidden' name='product_id' value='{p['id']}'><button type='submit'>-1</button></form>"
            f"<form method='post' action='/cart/add' class='inline-form'><input type='hidden' name='product_id' value='{p['id']}'><button type='submit'>+1</button></form>"
            f"</td></tr>"
        )
    html = f"""
    <table>
      <thead><tr><th>상품</th><th>가격</th><th>수량</th><th>합계</th><th>조정</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
    <div class='total-box'>총합: <strong>{total} 크레딧</strong></div>
    """
    return html, total


@app.route('/cart/add', methods=['POST'])
def cart_add():
    user = current_user()
    if not user or user['role'] != 'user':
        return redirect(url_for('login'))
    product_id = request.form.get('product_id')
    with closing(get_db()) as conn:
        product = conn.execute('SELECT * FROM products WHERE id = ?', (product_id,)).fetchone()
    if not product or not product['is_active']:
        flash('상품을 찾을 수 없습니다.', 'error')
        return redirect(url_for('shop'))
    if product['is_sold_out'] or product['stock_qty'] <= 0:
        flash('품절된 상품입니다.', 'error')
        return redirect(url_for('shop'))
    cart = cart_get()
    current_qty = cart.get(product_id, 0)
    if current_qty + 1 > product['stock_qty']:
        flash('재고보다 많이 담을 수 없습니다.', 'error')
        return redirect(url_for('shop'))
    cart[product_id] = current_qty + 1
    cart_save(cart)
    flash('장바구니에 담았습니다.', 'success')
    return redirect(url_for('shop'))


@app.route('/cart/decrease', methods=['POST'])
def cart_decrease():
    user = current_user()
    if not user or user['role'] != 'user':
        return redirect(url_for('login'))
    product_id = request.form.get('product_id')
    cart = cart_get()
    if product_id in cart:
        cart[product_id] -= 1
        if cart[product_id] <= 0:
            del cart[product_id]
    cart_save(cart)
    flash('장바구니를 수정했습니다.', 'success')
    return redirect(url_for('shop'))


@app.route('/cart/clear', methods=['POST'])
def cart_clear_route():
    cart_clear()
    flash('장바구니를 비웠습니다.', 'success')
    return redirect(url_for('shop'))


@app.route('/order/create', methods=['POST'])
def order_create():
    user = current_user()
    if not user or user['role'] != 'user':
        return redirect(url_for('login'))

    cart = cart_get()
    note = request.form.get('note', '').strip()
    ids = [int(pid) for pid, qty in cart.items() if qty > 0]
    if not ids:
        flash('장바구니가 비어 있습니다.', 'error')
        return redirect(url_for('shop'))

    with closing(get_db()) as conn:
        fresh_user = conn.execute('SELECT * FROM users WHERE id = ?', (user['id'],)).fetchone()
        marks = ','.join('?' for _ in ids)
        products = conn.execute(f'SELECT * FROM products WHERE id IN ({marks}) AND is_active = 1', ids).fetchall()
        product_map = {str(p['id']): p for p in products}

        total = 0
        items = []
        for pid, qty in cart.items():
            if qty <= 0 or pid not in product_map:
                continue
            p = product_map[pid]
            if p['is_sold_out'] or p['stock_qty'] <= 0:
                flash(f"{p['name']} 상품이 품절되었습니다.", 'error')
                return redirect(url_for('shop'))
            if qty > p['stock_qty']:
                flash(f"{p['name']} 재고가 부족합니다. 남은 수량: {p['stock_qty']}", 'error')
                return redirect(url_for('shop'))
            line_total = p['price'] * qty
            total += line_total
            items.append((p, qty, line_total))

        if not items:
            flash('유효한 상품이 없습니다.', 'error')
            return redirect(url_for('shop'))

        if fresh_user['balance'] < total:
            flash('크레딧이 부족합니다.', 'error')
            return redirect(url_for('shop'))

        conn.execute('UPDATE users SET balance = balance - ? WHERE id = ?', (total, fresh_user['id']))
        order_cur = conn.execute(
            'INSERT INTO orders (user_id, total_price, note, status, created_at) VALUES (?, ?, ?, \'접수\', ?)',
            (fresh_user['id'], total, note, now())
        )
        order_id = order_cur.lastrowid

        for p, qty, line_total in items:
            conn.execute(
                'INSERT INTO order_items (order_id, product_id, product_name, unit_price, quantity, line_total) VALUES (?, ?, ?, ?, ?, ?)',
                (order_id, p['id'], p['name'], p['price'], qty, line_total)
            )
            new_stock = p['stock_qty'] - qty
            sold_out_flag = 1 if new_stock <= 0 else 0
            conn.execute(
                'UPDATE products SET stock_qty = ?, is_sold_out = ? WHERE id = ?',
                (new_stock, sold_out_flag, p['id'])
            )

        conn.execute(
            'INSERT INTO credit_logs (user_id, amount, kind, memo, created_at) VALUES (?, ?, \'order\', ?, ?)',
            (fresh_user['id'], -total, f'주문 #{order_id}', now())
        )
        conn.commit()

    cart_clear()
    flash('주문이 접수되었습니다. 크레딧이 자동 차감되었습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/charge', methods=['POST'])
def admin_charge():
    if not require_admin():
        return redirect(url_for('login'))
    user_id = request.form.get('user_id', type=int)
    amount = request.form.get('amount', type=int)
    memo = request.form.get('memo', '').strip()
    if not user_id or not amount or amount <= 0:
        flash('올바른 정보를 입력해 주세요.', 'error')
        return redirect(url_for('dashboard'))
    with closing(get_db()) as conn:
        target = conn.execute("SELECT * FROM users WHERE id = ? AND role='user'", (user_id,)).fetchone()
        if not target:
            flash('대상 사용자를 찾을 수 없습니다.', 'error')
            return redirect(url_for('dashboard'))
        conn.execute('UPDATE users SET balance = balance + ? WHERE id = ?', (amount, target['id']))
        conn.execute(
            'INSERT INTO credit_logs (user_id, amount, kind, memo, created_at) VALUES (?, ?, \'charge\', ?, ?)',
            (target['id'], amount, memo or '관리자 수동 충전', now())
        )
        conn.commit()
    flash('크레딧 충전이 완료되었습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/product/add', methods=['POST'])
def admin_product_add():
    if not require_admin():
        return redirect(url_for('login'))
    name = request.form.get('name', '').strip()
    price = request.form.get('price', type=int)
    image_url = request.form.get('image_url', '').strip()
    stock_qty = request.form.get('stock_qty', type=int)
    description = request.form.get('description', '').strip()
    if not name or price is None or price < 0 or stock_qty is None or stock_qty < 0:
        flash('상품명, 가격, 재고를 올바르게 입력해 주세요.', 'error')
        return redirect(url_for('dashboard'))
    sold_out_flag = 1 if stock_qty == 0 else 0
    with closing(get_db()) as conn:
        conn.execute(
            'INSERT INTO products (name, price, image_url, stock_qty, is_sold_out, is_active, description, created_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?)',
            (name, price, image_url, stock_qty, sold_out_flag, description, now())
        )
        conn.commit()
    flash('상품이 추가되었습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/product/update', methods=['POST'])
def admin_product_update():
    if not require_admin():
        return redirect(url_for('login'))
    product_id = request.form.get('product_id', type=int)
    name = request.form.get('name', '').strip()
    price = request.form.get('price', type=int)
    image_url = request.form.get('image_url', '').strip()
    stock_qty = request.form.get('stock_qty', type=int)
    description = request.form.get('description', '').strip()
    if not product_id or not name or price is None or price < 0 or stock_qty is None or stock_qty < 0:
        flash('상품 수정값이 올바르지 않습니다.', 'error')
        return redirect(url_for('dashboard'))
    sold_out_flag = 1 if stock_qty == 0 else 0
    with closing(get_db()) as conn:
        conn.execute(
            'UPDATE products SET name = ?, price = ?, image_url = ?, stock_qty = ?, is_sold_out = ?, description = ? WHERE id = ?',
            (name, price, image_url, stock_qty, sold_out_flag, description, product_id)
        )
        conn.commit()
    flash('상품이 수정되었습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/product/delete', methods=['POST'])
def admin_product_delete():
    if not require_admin():
        return redirect(url_for('login'))
    product_id = request.form.get('product_id', type=int)
    if not product_id:
        flash('상품 ID가 올바르지 않습니다.', 'error')
        return redirect(url_for('dashboard'))
    with closing(get_db()) as conn:
        conn.execute('DELETE FROM products WHERE id = ?', (product_id,))
        conn.commit()
    flash('상품이 삭제되었습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/product/toggle-soldout', methods=['POST'])
def admin_product_toggle_soldout():
    if not require_admin():
        return redirect(url_for('login'))
    product_id = request.form.get('product_id', type=int)
    with closing(get_db()) as conn:
        product = conn.execute('SELECT * FROM products WHERE id = ?', (product_id,)).fetchone()
        if not product:
            flash('상품을 찾을 수 없습니다.', 'error')
            return redirect(url_for('dashboard'))
        new_val = 0 if product['is_sold_out'] else 1
        if new_val == 0 and product['stock_qty'] <= 0:
            flash('재고가 0개라 품절 해제할 수 없습니다. 먼저 재고를 늘려주세요.', 'error')
            return redirect(url_for('dashboard'))
        conn.execute('UPDATE products SET is_sold_out = ? WHERE id = ?', (new_val, product_id))
        conn.commit()
    flash('품절 상태를 변경했습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/product/toggle-active', methods=['POST'])
def admin_product_toggle_active():
    if not require_admin():
        return redirect(url_for('login'))
    product_id = request.form.get('product_id', type=int)
    with closing(get_db()) as conn:
        product = conn.execute('SELECT * FROM products WHERE id = ?', (product_id,)).fetchone()
        if not product:
            flash('상품을 찾을 수 없습니다.', 'error')
            return redirect(url_for('dashboard'))
        new_val = 0 if product['is_active'] else 1
        conn.execute('UPDATE products SET is_active = ? WHERE id = ?', (new_val, product_id))
        conn.commit()
    flash('노출 상태를 변경했습니다.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/admin/order-status', methods=['POST'])
def admin_order_status():
    if not require_admin():
        return redirect(url_for('login'))
    order_id = request.form.get('order_id', type=int)
    status = request.form.get('status', '').strip()
    if not order_id or status not in ORDER_STATUSES:
        flash('잘못된 요청입니다.', 'error')
        return redirect(url_for('dashboard'))
    with closing(get_db()) as conn:
        conn.execute('UPDATE orders SET status = ? WHERE id = ?', (status, order_id))
        conn.commit()
    flash('주문 상태를 변경했습니다.', 'success')
    return redirect(url_for('dashboard'))


if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=5000, debug=True)
