from flask import Flask, render_template, request, redirect, url_for, flash, session, send_from_directory, jsonify
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import json
import os
from datetime import datetime
from sqlalchemy import func
from functools import wraps

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///receipts.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

db = SQLAlchemy(app)
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# -----------------------------
# Models
# -----------------------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    fields = db.relationship('ReceiptField', backref='category', lazy=True, cascade='all, delete-orphan')

class ReceiptField(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    field_type = db.Column(db.String(20), nullable=False)  # text, number, date, textarea, file
    required = db.Column(db.Boolean, default=False)
    order = db.Column(db.Integer, default=0)

class Receipt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    receipt_number = db.Column(db.String(50), unique=True, nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'), nullable=False)
    date = db.Column(db.DateTime, default=datetime.utcnow)
    fields_data = db.Column(db.Text)  # JSON string
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

    # NEW FIELDS
    customer_name = db.Column(db.String(100), nullable=True)
    total_amount = db.Column(db.Float, nullable=True)
    attachment_filename = db.Column(db.String(200), nullable=True)
    status = db.Column(db.String(20), default='pending')

# -----------------------------
# Helpers
# -----------------------------
def get_next_receipt_number(category_id):
    category = Category.query.get(category_id)
    if not category:
        return f"CAT{category_id}-{datetime.now().strftime('%Y%m%d')}-001"
    
    today = datetime.now().strftime('%Y%m%d')
    prefix = f"{category.name[:3].upper()}-{today}"
    
    last_receipt = Receipt.query.filter(
        func.substr(Receipt.receipt_number, 1, len(prefix)) == prefix
    ).order_by(Receipt.receipt_number.desc()).first()
    
    if last_receipt:
        num = int(last_receipt.receipt_number.split('-')[-1]) + 1
        return f"{prefix}-{num:03d}"
    return f"{prefix}-001"

def login_required(f):
    @wraps(f)
    def wrap(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return wrap

def current_user():
    if 'user_id' in session:
        return User.query.get(session['user_id'])
    return None

# -----------------------------
# Routes
# -----------------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('index'))  # Already logged in

    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password_hash, password):
            session['user_id'] = user.id
            flash('Logged in successfully!', 'success')
            return redirect(url_for('index'))
        
        flash('Invalid username or password. Use: genify/genify11 or psykii/31210151', 'error')
    
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('user_id', None)
    flash('Logged out successfully.', 'success')
    return redirect(url_for('login'))

@app.route('/')
@login_required
def index():
    user_receipts = Receipt.query.filter_by(user_id=session['user_id']).order_by(Receipt.date.desc()).limit(10).all()
    categories = Category.query.order_by(Category.name).all()
    return render_template('index.html', receipts=user_receipts, categories=categories)

# -----------------------------
# Category Routes
# -----------------------------
@app.route('/categories')
@login_required
def categories():
    categories = Category.query.order_by(Category.name).all()
    return render_template('categories.html', categories=categories)

@app.route('/category/<int:category_id>')
@login_required
def category_fields(category_id):
    category = Category.query.get_or_404(category_id)
    fields = ReceiptField.query.filter_by(category_id=category_id).order_by(ReceiptField.order).all()
    return render_template('category_fields.html', category=category, fields=fields)

@app.route('/category/new', methods=['GET', 'POST'])
@login_required
def new_category():
    if request.method == 'POST':
        name = request.form['name']
        category = Category(name=name)
        db.session.add(category)
        db.session.commit()
        flash('Category created successfully!', 'success')
        return redirect(url_for('categories'))
    return render_template('edit_category.html', category=None)

@app.route('/category/<int:category_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_category(category_id):
    category = Category.query.get_or_404(category_id)
    if request.method == 'POST':
        category.name = request.form['name']
        db.session.commit()
        flash('Category updated successfully!', 'success')
        return redirect(url_for('categories'))
    return render_template('edit_category.html', category=category)

@app.route('/category/<int:category_id>/delete', methods=['POST'])
@login_required
def delete_category(category_id):
    category = Category.query.get_or_404(category_id)
    db.session.delete(category)
    db.session.commit()
    flash('Category deleted successfully!', 'success')
    return redirect(url_for('categories'))

# -----------------------------
# Field Routes
# -----------------------------
@app.route('/category/<int:category_id>/field/new', methods=['GET', 'POST'])
@login_required
def new_field(category_id):
    if request.method == 'POST':
        field = ReceiptField(
            category_id=category_id,
            name=request.form['name'],
            field_type=request.form['field_type'],
            required='required' in request.form,
            order=ReceiptField.query.filter_by(category_id=category_id).count() + 1
        )
        db.session.add(field)
        db.session.commit()
        flash('Field created successfully!', 'success')
        return redirect(url_for('category_fields', category_id=category_id))
    return render_template('edit_field.html', field=None, category_id=category_id)

@app.route('/field/<int:field_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_field(field_id):
    field = ReceiptField.query.get_or_404(field_id)
    category_id = field.category_id
    if request.method == 'POST':
        field.name = request.form['name']
        field.field_type = request.form['field_type']
        field.required = 'required' in request.form
        db.session.commit()
        flash('Field updated successfully!', 'success')
        return redirect(url_for('category_fields', category_id=category_id))
    return render_template('edit_field.html', field=field, category_id=category_id)

@app.route('/field/<int:field_id>/delete', methods=['POST'])
@login_required
def delete_field(field_id):
    field = ReceiptField.query.get_or_404(field_id)
    category_id = field.category_id
    db.session.delete(field)
    db.session.commit()
    flash('Field deleted successfully!', 'success')
    return redirect(url_for('category_fields', category_id=category_id))

# -----------------------------
# Receipt Routes
# -----------------------------
@app.route('/receipt/new/<int:category_id>')
@login_required
def new_receipt_form(category_id):
    category = Category.query.get_or_404(category_id)
    fields = ReceiptField.query.filter_by(category_id=category_id).order_by(ReceiptField.order).all()
    next_number = get_next_receipt_number(category_id)
    return render_template('new_receipt.html', category=category, fields=fields, next_number=next_number)

@app.route('/receipt/new/<int:category_id>', methods=['POST'])
@login_required
def create_receipt(category_id):
    fields_data = {}
    for field in ReceiptField.query.filter_by(category_id=category_id).all():
        field_key = f"field_{field.id}"
        if field.field_type == 'file':
            if field_key in request.files:
                file = request.files[field_key]
                if file.filename:
                    filename = secure_filename(file.filename)
                    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                    file.save(filepath)
                    fields_data[field.name] = filename
        else:
            value = request.form.get(field_key, '')
            if value:
                fields_data[field.name] = value
    
    receipt = Receipt(
            receipt_number=get_next_receipt_number(category_id),
            category_id=category_id,
            fields_data=json.dumps(fields_data),
            user_id=session['user_id'],
            customer_name=request.form.get('customer_name', 'Unknown'),
            total_amount=float(request.form.get('total_amount', 0)),
            status='pending'
    )
    db.session.add(receipt)
    db.session.commit()
    flash('Receipt created successfully!', 'success')
    return redirect(url_for('all_receipts'))

@app.route('/receipts')
@login_required
def all_receipts():
    search_query = request.args.get('search', '')
    receipts_query = Receipt.query.filter_by(user_id=session['user_id'])
    
    if search_query:
        receipts_query = receipts_query.filter(Receipt.receipt_number.ilike(f'%{search_query}%'))
    
    receipts = receipts_query.order_by(Receipt.date.desc()).all()
    category_map = {c.id: c.name for c in Category.query.all()}
    
    return render_template('all_receipts.html', 
                         receipts=receipts, 
                         category_map=category_map, 
                         search_query=search_query)

@app.route('/receipt/<int:receipt_id>')
@login_required
def view_receipt(receipt_id):
    receipt = Receipt.query.filter_by(id=receipt_id, user_id=session['user_id']).first_or_404()
    category = Category.query.get(receipt.category_id)
    
    fields_data = {}
    try:
        fields_data = json.loads(receipt.fields_data or '{}')
    except json.JSONDecodeError:
        fields_data = {}
    
    fields = ReceiptField.query.filter_by(category_id=category.id).order_by(ReceiptField.order).all()
    return render_template('view_receipt.html', receipt=receipt, category=category, fields=fields, fields_data=fields_data)

@app.route('/receipt/<int:receipt_id>/print')
@login_required
def print_receipt(receipt_id):
    receipt = Receipt.query.filter_by(id=receipt_id, user_id=session['user_id']).first_or_404()
    category = Category.query.get(receipt.category_id)
    
    fields_data = {}
    try:
        fields_data = json.loads(receipt.fields_data or '{}')
    except json.JSONDecodeError:
        fields_data = {}
    
    fields = ReceiptField.query.filter_by(category_id=category.id).order_by(ReceiptField.order).all()
    return render_template('print_receipt.html', receipt=receipt, category=category, fields=fields, fields_data=fields_data)

# -----------------------------
# File Uploads & API
# -----------------------------
@app.route('/uploads/<filename>')
@login_required
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.route('/api/receipts')
@login_required
def api_receipts():
    receipts = Receipt.query.filter_by(user_id=session['user_id']).order_by(Receipt.date.desc()).limit(50).all()
    category_map = {c.id: c.name for c in Category.query.all()}
    
    data = []
    for r in receipts:
        data.append({
            'id': r.id,
            'number': r.receipt_number,
            'category': category_map.get(r.category_id, 'Unknown'),
            'date': r.date.strftime('%Y-%m-%d %H:%M')
        })
    return jsonify(data)

# -----------------------------
# Error Handling
# -----------------------------
@app.errorhandler(404)
def page_not_found(e):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    return render_template('404.html'), 404

# -----------------------------
# App Run & DB Seed
# -----------------------------
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        
        # Seed default users
        default_users = [
            {'username': 'genify', 'password': 'genify11'},
            {'username': 'psykii', 'password': '31210151'}
        ]
        
        for user_data in default_users:
            if not User.query.filter_by(username=user_data['username']).first():
                user = User(
                    username=user_data['username'],
                    password_hash=generate_password_hash(user_data['password'])
                )
                db.session.add(user)
        db.session.commit()
    
    app.run(debug=True)