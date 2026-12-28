from django.shortcuts import render
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Sum, Count, Q
from django.utils import timezone
from datetime import timedelta, datetime
import json, uuid, os
from django.conf import settings
from django.contrib.auth.decorators import login_required
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from .models import Cliente, Producto, Presupuesto, ItemPresupuesto, ListaPrecio, ItemListaPrecio, Venta, ItemVenta, MovimientoCaja, RegistroAcceso, CuentaFiado, PagoFiado
from django.db import transaction

DATOS_EMPRESA = {
    "whatsapp": "2983512672 / 3843400199",
    "direccion": "Ruta 89 Km. Quimili, SGO",
    "instagram": "halcon_equipamientos",
    "validez": "15 días",
    "seña": "10%",
    "alias": "halconequipamientos",
    "condiciones": "Se reserva con seña del 10%. Validez 15 días.",
    "footer": "¡Gracias por confiar en HALCÓN EQUIPAMIENTOS!"
}

def _log_accion(request, accion):
    try:
        ip = request.META.get('REMOTE_ADDR')
        user = request.user.username if request.user.is_authenticated else 'anon'
        with transaction.atomic():
            RegistroAcceso.objects.create(usuario=user, accion=str(accion)[:190], ip=ip)
    except:
        pass

def _es_fiado(forma_pago):
    return str(forma_pago or '').strip().upper() == 'CUENTA_CORRIENTE'

def _crear_cuenta_fiado(venta):
    cuenta, _ = CuentaFiado.objects.get_or_create(
        venta=venta,
        defaults={
            'cliente': venta.cliente,
            'origen': 'VENTA',
            'monto_total': venta.total,
            'saldo': venta.total,
            'pagado': 0,
            'nota': f"Venta {venta.codigo}",
        }
    )
    return cuenta

@login_required
def dashboard(request):
    hoy = timezone.now()
    hace_30 = hoy - timedelta(days=30)
    ventas_qs = Venta.objects.select_related('cliente').order_by('-fecha_venta')
    ventas_recientes = ventas_qs[:15]
    presupuestos = Presupuesto.objects.select_related('cliente').exclude(id__in=Venta.objects.filter(presupuesto__isnull=False).values_list('presupuesto_id', flat=True)).order_by('-creado')[:10]
    total_acum = ventas_qs.aggregate(Sum('total'))['total__sum'] or 0
    total_mes = ventas_qs.filter(fecha_venta__year=hoy.year, fecha_venta__month=hoy.month).aggregate(Sum('total'))['total__sum'] or 0
    count_mes = ventas_qs.filter(fecha_venta__year=hoy.year, fecha_venta__month=hoy.month).count()
    MESES = ['', 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
    nombre_mes = MESES[hoy.month]
    count_total = ventas_qs.count()
    ticket_prom = total_acum / count_total if count_total else 0
    top_productos = ItemVenta.objects.values('producto__codigo','producto__nombre').annotate(veces=Count('id')).order_by('-veces')[:5]
    try:
        stock_bajo = Producto.objects.filter(stock__lte=3).order_by('stock')[:10]
    except Exception:
        stock_bajo = Producto.objects.filter(stock__lte=3).values('id','codigo','nombre','stock').order_by('stock')[:10]
    clientes_nuevos = Cliente.objects.order_by('-creado')[:5]
    categorias = Producto.objects.values_list('categoria', flat=True).distinct().order_by('categoria')
    ingresos_mes = MovimientoCaja.objects.filter(tipo='INGRESO', fecha__gte=hace_30).aggregate(Sum('monto'))['monto__sum'] or 0
    egresos_mes = MovimientoCaja.objects.filter(tipo='EGRESO', fecha__gte=hace_30).aggregate(Sum('monto'))['monto__sum'] or 0
    total_ingresos = MovimientoCaja.objects.filter(tipo='INGRESO').aggregate(Sum('monto'))['monto__sum'] or 0
    total_egresos = MovimientoCaja.objects.filter(tipo='EGRESO').aggregate(Sum('monto'))['monto__sum'] or 0
    saldo_caja = total_ingresos - total_egresos
    movimientos_caja = MovimientoCaja.objects.order_by('-fecha')[:10]
    return render(request, 'dashboard.html', {
        'total_acum': total_acum, 'total_mes': total_mes, 'count_mes': count_mes,
        'nombre_mes': nombre_mes,
        'count_total': count_total, 'ticket_prom': ticket_prom,
        'presupuestos': presupuestos, 'ventas_recientes': ventas_recientes,
        'top_productos': top_productos, 'stock_bajo': stock_bajo,
        'clientes_nuevos': clientes_nuevos, 'categorias': categorias, 'datos': DATOS_EMPRESA,
        'ingresos_mes': ingresos_mes, 'egresos_mes': egresos_mes,
        'saldo_caja': saldo_caja, 'movimientos_caja': movimientos_caja
    })

@login_required
def caja_view(request):
    mes_param = request.GET.get('mes','')
    tipo_param = request.GET.get('tipo','')
    movimientos = MovimientoCaja.objects.all().order_by('-fecha')
    if tipo_param in ['INGRESO','EGRESO']:
        movimientos = movimientos.filter(tipo=tipo_param)
    if mes_param:
        try:
            year, month = map(int, mes_param.split('-'))
            movimientos = movimientos.filter(fecha__year=year, fecha__month=month)
        except:
            mes_param = ""
    ingresos_filtrados = movimientos.filter(tipo='INGRESO').aggregate(Sum('monto'))['monto__sum'] or 0
    egresos_filtrados = movimientos.filter(tipo='EGRESO').aggregate(Sum('monto'))['monto__sum'] or 0
    balance_filtrado = ingresos_filtrados - egresos_filtrados
    count_ingresos = movimientos.filter(tipo='INGRESO').count()
    count_egresos = movimientos.filter(tipo='EGRESO').count()
    total_ing = MovimientoCaja.objects.filter(tipo='INGRESO').aggregate(Sum('monto'))['monto__sum'] or 0
    total_egr = MovimientoCaja.objects.filter(tipo='EGRESO').aggregate(Sum('monto'))['monto__sum'] or 0
    saldo_actual = total_ing - total_egr
    movimientos_list = list(movimientos.select_related('venta')[:200])
    movimientos_rev = list(reversed(movimientos_list))
    temp = 0
    acum_map = {}
    for m in movimientos_rev:
        if m.tipo == 'INGRESO':
            temp += float(m.monto)
        else:
            temp -= float(m.monto)
        acum_map[m.id] = temp
    for m in movimientos_list:
        m.saldo_acum = acum_map.get(m.id, 0)
    meses_qs = MovimientoCaja.objects.dates('fecha','month',order='DESC')
    meses_disponibles = [{'value': d.strftime('%Y-%m'), 'label': d.strftime('%m/%Y')} for d in meses_qs]
    if mes_param:
        try:
            y,m = map(int, mes_param.split('-'))
            mes_label = datetime(y,m,1).strftime('%m/%Y')
        except:
            mes_label = "Filtrado"
    else:
        mes_label = "Mes Actual" if not tipo_param else tipo_param
    return render(request, 'caja.html', {
        'movimientos': movimientos_list,
        'saldo_actual': saldo_actual,
        'ingresos_filtrados': ingresos_filtrados,
        'egresos_filtrados': egresos_filtrados,
        'balance_filtrado': balance_filtrado,
        'count_ingresos': count_ingresos,
        'count_egresos': count_egresos,
        'mes_label': mes_label,
        'meses_disponibles': meses_disponibles,
        'mes_seleccionado': mes_param,
        'tipo_seleccionado': tipo_param,
    })

@login_required
@csrf_exempt
def api_caja_eliminar(request):
    if request.method == 'POST':
        try:
            d = json.loads(request.body)
            mid = d.get('id')
            MovimientoCaja.objects.filter(id=mid).delete()
            _log_accion(request, f"Elimino mov caja {mid}")
            return JsonResponse({'ok': True})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False})

@login_required
def productos_view(request):
    try:
        categorias = Producto.objects.values_list('categoria', flat=True).distinct().order_by('categoria')
        count_p = Producto.objects.count()
    except Exception:
        categorias = []
        count_p = 0
    return render(request, 'productos.html', {'categorias': categorias, 'count_productos': count_p, 'datos': DATOS_EMPRESA})

@login_required
def listas_view(request):
    try:
        listas = ListaPrecio.objects.prefetch_related('items__producto').all().order_by('nombre')
        list(listas[:1])
    except Exception:
        listas = ListaPrecio.objects.all().order_by('nombre')
    return render(request, 'listas.html', {'listas': listas, 'datos': DATOS_EMPRESA})

@login_required
def presupuestos_view(request):
    presupuestos = Presupuesto.objects.select_related('cliente').prefetch_related('items__producto').order_by('-creado')[:100]
    try:
        productos = Producto.objects.all().order_by('codigo')
    except Exception:
        productos = Producto.objects.values('id','codigo','nombre','precio','stock','categoria').order_by('codigo')
    clientes = Cliente.objects.all().order_by('-creado')[:100]
    listas = ListaPrecio.objects.all()
    total_acum = Presupuesto.objects.aggregate(Sum('total'))['total__sum'] or 0
    return render(request, 'lista.html', {
        'presupuestos': presupuestos, 'productos': productos,
        'clientes': clientes, 'listas': listas,
        'total_acumulado': total_acum, 'count': presupuestos.count(),
        'datos': DATOS_EMPRESA
    })

@login_required
def ventas_view(request):
    ventas = Venta.objects.select_related('cliente','presupuesto').order_by('-fecha_venta')[:200]
    total_ventas = Venta.objects.aggregate(Sum('total'))['total__sum'] or 0
    ventas_hoy = Venta.objects.filter(fecha_venta__date=timezone.now().date()).aggregate(Sum('total'))['total__sum'] or 0
    count_ventas = Venta.objects.count()
    ticket_promedio = total_ventas / count_ventas if count_ventas else 0
    presupuestos = Presupuesto.objects.select_related('cliente').order_by('-creado')[:20]
    total_efectivo = Venta.objects.filter(forma_pago='EFECTIVO').aggregate(Sum('total'))['total__sum'] or 0
    total_transfer = Venta.objects.filter(forma_pago='TRANSFERENCIA').aggregate(Sum('total'))['total__sum'] or 0
    total_tarjeta = total_ventas - total_efectivo - total_transfer
    return render(request, 'ventas.html', {
        'ventas': ventas, 'total_ventas': total_ventas, 'ventas_hoy': ventas_hoy,
        'count_ventas': count_ventas, 'ticket_promedio': ticket_promedio,
        'total_efectivo': total_efectivo, 'total_transfer': total_transfer,
        'total_tarjeta': total_tarjeta, 'presupuestos': presupuestos, 'datos': DATOS_EMPRESA
    })

@login_required
def api_buscar_productos(request):
    q = request.GET.get('q','').strip()
    cat = request.GET.get('cat','TODOS').strip().upper()
    try:
        productos = Producto.objects.all()
        if cat != 'TODOS':
            productos = productos.filter(categoria__iexact=cat)
        if q:
            productos = productos.filter(Q(codigo__icontains=q) | Q(nombre__icontains=q) | Q(barcode__icontains=q))
        productos = productos.order_by('nombre')[:5000]
        data = []
        for p in productos:
            fecha_precio = None
            fecha_stock = None
            try:
                fecha_precio = p.fecha_ultimo_cambio_precio.isoformat() if getattr(p, 'fecha_ultimo_cambio_precio', None) else None
            except Exception:
                fecha_precio = None
            try:
                fecha_stock = p.fecha_ultimo_cambio_stock.isoformat() if getattr(p, 'fecha_ultimo_cambio_stock', None) else None
            except Exception:
                fecha_stock = None
            data.append({
                'id': p.id,
                'codigo': p.codigo,
                'barcode': p.barcode or '',
                'nombre': p.nombre,
                'precio': float(p.precio),
                'stock': p.stock,
                'categoria': p.categoria or 'OTRO',
                'fecha_ultimo_cambio_precio': fecha_precio,
                'fecha_ultimo_cambio_stock': fecha_stock,
            })
        return JsonResponse(data, safe=False)
    except Exception as e:
        try:
            productos = Producto.objects.all()
            if cat != 'TODOS':
                productos = productos.filter(categoria__iexact=cat)
            if q:
                productos = productos.filter(Q(codigo__icontains=q) | Q(nombre__icontains=q) | Q(barcode__icontains=q))
            productos = productos.values('id','codigo','barcode','nombre','precio','stock','categoria').order_by('nombre')[:5000]
            data = []
            for p in productos:
                data.append({
                    'id': p['id'],
                    'codigo': p['codigo'],
                    'barcode': p['barcode'] or '',
                    'nombre': p['nombre'],
                    'precio': float(p['precio']),
                    'stock': p['stock'],
                    'categoria': p['categoria'] or 'OTRO',
                    'fecha_ultimo_cambio_precio': None,
                    'fecha_ultimo_cambio_stock': None,
                })
            return JsonResponse(data, safe=False)
        except Exception as e2:
            import traceback; traceback.print_exc()
            return JsonResponse([], safe=False)

@login_required
@csrf_exempt
def api_guardar_producto(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        prod_id = d.get('id')
        if prod_id in ('', 0, '0', None):
            prod_id = None
        else:
            try: prod_id = int(prod_id)
            except: prod_id = None
        p = Producto.objects.get(id=prod_id) if prod_id else Producto()
        es_nuevo = prod_id is None
        precio_viejo = float(p.precio) if not es_nuevo else 0
        stock_viejo = int(p.stock) if not es_nuevo else 0
        codigo = str(d.get('codigo','')).strip()
        if codigo.endswith('.0'): codigo = codigo[:-2]
        nombre = str(d.get('nombre','')).strip()
        if not codigo or not nombre:
            return JsonResponse({'ok': False, 'error': 'Falta código y nombre'})
        qs_codigo = Producto.objects.filter(codigo__iexact=codigo)
        if prod_id: qs_codigo = qs_codigo.exclude(id=prod_id)
        if qs_codigo.exists():
            return JsonResponse({'ok': False, 'error': f'Ya existe {codigo}'})
        precio_anterior = float(p.precio) if getattr(p, 'precio', None) else 0
        stock_anterior = int(p.stock) if getattr(p, 'stock', None) else 0
        p.codigo = codigo
        p.barcode = str(d.get('barcode','')).strip() or None
        p.nombre = nombre
        p.categoria = str(d.get('categoria','OTRO')).strip() or 'OTRO'
        try: p.precio = float(str(d.get('precio',0)).replace(',','.'))
        except: p.precio = 0
        try: p.stock = int(float(str(d.get('stock',0)).replace(',','.')))
        except: p.stock = 0
        try:
            if abs(float(p.precio) - float(precio_anterior)) > 0.01:
                p.fecha_ultimo_cambio_precio = timezone.now()
            if int(p.stock) != int(stock_anterior):
                p.fecha_ultimo_cambio_stock = timezone.now()
        except:
            pass
        p.save()
        if not es_nuevo and (precio_viejo != float(p.precio) or stock_viejo != int(p.stock)):
            _log_accion(request, f"Cambio Producto {p.codigo}: precio {precio_viejo}->{p.precio} stock {stock_viejo}->{p.stock}")
        else:
            _log_accion(request, f"Creo/Edito Producto {p.codigo}")
        return JsonResponse({'ok': True, 'id': p.id})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def crear_presupuesto(request):
    if request.method == 'POST':
        data = json.loads(request.body)
        cliente, _ = Cliente.objects.get_or_create(nombre=data['cliente_nombre'].strip(), defaults={'telefono': data.get('telefono','')})
        if data.get('telefono'):
            cliente.telefono = data.get('telefono')
            cliente.save()
        codigo = f"HAL-{uuid.uuid4().hex[:4].upper()}"
        pres = Presupuesto.objects.create(codigo=codigo, cliente=cliente, vehiculo=data.get('vehiculo',''), colocacion=data.get('colocacion',0), subtotal=data.get('subtotal',0), total=data.get('total',0))
        for it in data.get('items',[]):
            prod = Producto.objects.get(id=it['id'])
            precio_item = it.get('precio', it.get('precio_unitario', prod.precio))
            try:
                ItemPresupuesto.objects.create(presupuesto=pres, producto=prod, cantidad=it['cantidad'], precio=precio_item, precio_unitario=precio_item)
            except TypeError:
                ItemPresupuesto.objects.create(presupuesto=pres, producto=prod, cantidad=it['cantidad'], precio=precio_item)
        return JsonResponse({'ok': True, 'codigo': codigo})
    return JsonResponse({'ok': False})

@login_required
def api_presupuesto_detalle(request, codigo):
    try:
        pres = Presupuesto.objects.select_related('cliente').prefetch_related('items__producto').get(codigo=str(codigo).strip().upper())
    except Presupuesto.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Presupuesto no encontrado'})
    if Venta.objects.filter(presupuesto=pres).exists():
        return JsonResponse({'ok': False, 'error': 'Este presupuesto ya es una venta, no se puede editar'})
    items = []
    for it in pres.items.all():
        if not it.producto:
            continue
        precio = getattr(it, 'precio_unitario', None) or getattr(it, 'precio', 0) or it.producto.precio
        items.append({
            'id': it.producto.id,
            'codigo': it.producto.codigo,
            'nombre': it.producto.nombre,
            'cantidad': int(it.cantidad or 1),
            'precio': float(precio),
        })
    return JsonResponse({
        'ok': True,
        'codigo': pres.codigo,
        'cliente_nombre': pres.cliente.nombre if pres.cliente else '',
        'telefono': (pres.cliente.telefono or '') if pres.cliente else '',
        'vehiculo': pres.vehiculo or '',
        'colocacion': float(pres.colocacion or 0),
        'subtotal': float(pres.subtotal or 0),
        'total': float(pres.total or 0),
        'items': items,
    })

@login_required
@csrf_exempt
def api_editar_presupuesto(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        data = json.loads(request.body)
        codigo = str(data.get('codigo') or '').strip().upper()
        if not codigo:
            return JsonResponse({'ok': False, 'error': 'Falta codigo de presupuesto'})
        cliente_nombre = str(data.get('cliente_nombre', '') or '').strip()
        if not cliente_nombre:
            return JsonResponse({'ok': False, 'error': 'Falta cliente'})
        items_data = data.get('items', []) or []
        if len(items_data) == 0:
            return JsonResponse({'ok': False, 'error': 'Agrega al menos un producto'})
        try:
            pres = Presupuesto.objects.select_related('cliente').get(codigo=codigo)
        except Presupuesto.DoesNotExist:
            return JsonResponse({'ok': False, 'error': f'Presupuesto {codigo} no existe'})
        if Venta.objects.filter(presupuesto=pres).exists():
            venta = Venta.objects.filter(presupuesto=pres).first()
            return JsonResponse({'ok': False, 'error': f'No se puede editar {codigo} porque ya es la venta {venta.codigo}'})
        with transaction.atomic():
            cliente, _ = Cliente.objects.get_or_create(nombre=cliente_nombre, defaults={'telefono': data.get('telefono', '')})
            if data.get('telefono'):
                cliente.telefono = data.get('telefono')
                cliente.save()
            try:
                colocacion = float(str(data.get('colocacion', 0) or 0).replace(',', '.'))
            except:
                colocacion = 0
            subtotal = 0
            items_limpios = []
            for it in items_data:
                prod = Producto.objects.get(id=it['id'])
                cantidad = int(it.get('cantidad', 1) or 1)
                if cantidad < 1:
                    cantidad = 1
                try:
                    precio_item = float(str(it.get('precio', it.get('precio_unitario', prod.precio))).replace(',', '.'))
                except:
                    precio_item = float(prod.precio)
                subtotal += precio_item * cantidad
                items_limpios.append((prod, cantidad, precio_item))
            total_viejo = float(pres.total or 0)
            pres.cliente = cliente
            pres.vehiculo = data.get('vehiculo', '') or ''
            pres.colocacion = colocacion
            pres.subtotal = subtotal
            pres.total = subtotal + colocacion
            pres.save()
            ItemPresupuesto.objects.filter(presupuesto=pres).delete()
            for prod, cantidad, precio_item in items_limpios:
                try:
                    ItemPresupuesto.objects.create(presupuesto=pres, producto=prod, cantidad=cantidad, precio=precio_item, precio_unitario=precio_item)
                except TypeError:
                    ItemPresupuesto.objects.create(presupuesto=pres, producto=prod, cantidad=cantidad, precio=precio_item)
            _log_accion(request, f"Edito presupuesto {codigo} cliente {cliente.nombre} total {total_viejo} -> {pres.total} items {len(items_limpios)}")
        return JsonResponse({'ok': True, 'codigo': codigo, 'total': float(pres.total)})
    except Producto.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Uno de los productos no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def modificar_lista(request):
    if request.method == 'POST':
        data = json.loads(request.body)
        lista = ListaPrecio.objects.get(id=data['lista_id'])
        porcentaje = float(data['porcentaje'])
        if porcentaje == 0: return JsonResponse({'ok': False, 'error': 'Porcentaje 0'})
        factor = 1 + (porcentaje/100)
        _log_accion(request, f"Aplicar suba {porcentaje}% a lista {lista.nombre} - SOLO lista, no pisa producto base")
        for item in lista.items.select_related('producto').all():
            precio_base = float(item.precio or item.producto.precio)
            nuevo = round(precio_base * factor, 2)
            item.precio = nuevo
            item.precio_unitario = nuevo
            item.save()
        return JsonResponse({'ok': True})
    return JsonResponse({'ok': False})

@login_required
@csrf_exempt
def editar_precio_item_lista(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            item = ItemListaPrecio.objects.select_related('producto').get(id=data.get('item_id'))
            nuevo = float(data.get('precio'))
            if nuevo <= 0: return JsonResponse({'ok': False, 'error': 'precio debe ser > 0'})
            precio_viejo = float(item.precio)
            item.precio = nuevo
            item.precio_unitario = nuevo
            item.save()
            _log_accion(request, f"Edito precio en lista {item.lista.nombre} {item.producto.codigo}: {precio_viejo}->{nuevo} (NO pisa producto base)")
            return JsonResponse({'ok': True, 'nuevo_precio': nuevo})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False})

@login_required
@csrf_exempt
def api_sumar_stock(request):
    if request.method == 'POST':
        d=json.loads(request.body)
        p=Producto.objects.get(id=d['id'])
        viejo = p.stock
        p.stock += int(d['cantidad'])
        p.save()
        _log_accion(request, f"Suma stock {p.codigo}: {viejo}->{p.stock} (+{d['cantidad']})")
        return JsonResponse({'ok':True, 'nuevo_stock': p.stock})
    return JsonResponse({'ok':False})

@login_required
@csrf_exempt
def api_reponer_codigo(request):
    if request.method == 'POST':
        d=json.loads(request.body)
        try:
            p=Producto.objects.filter(Q(codigo__iexact=d['codigo'].strip()) | Q(barcode__iexact=d['codigo'].strip())).first()
            if not p: raise Exception('no encontrado')
            viejo = p.stock
            p.stock += int(d['cantidad'])
            p.save()
            _log_accion(request, f"Reponer {p.codigo}: {viejo}->{p.stock}")
            return JsonResponse({'ok':True})
        except:
            return JsonResponse({'ok':False, 'error':'Código no encontrado'})
    return JsonResponse({'ok':False})

@login_required
@csrf_exempt
def api_convertir_a_venta(request):
    if request.method == 'POST':
        data = json.loads(request.body)
        codigo_pres = data.get('codigo_presupuesto')
        forma_pago = data.get('forma_pago','EFECTIVO')
        vendedor_raw = str(data.get('vendedor','HALCON') or 'HALCON').strip().upper()
        if vendedor_raw in ['HALCON EQUIPAMIENTOS', 'HALCON', 'HALCÓN', 'HALCÓN EQUIPAMIENTOS']:
            vendedor = 'HALCON'
        elif vendedor_raw in ['ELECTROMECÁNICA DIAZ', 'ELECTROMECANICA DIAZ', 'DIAZ', 'ELECTROMECANICA']:
            vendedor = 'DIAZ'
        else:
            vendedor = 'HALCON'
        try:
            descuento_pct = float(data.get('descuento_porcentaje', 0) or 0)
        except:
            descuento_pct = 0
        if descuento_pct < 0:
            descuento_pct = 0
        if descuento_pct > 100:
            descuento_pct = 100
        try:
            pres = Presupuesto.objects.select_related('cliente').prefetch_related('items__producto').get(codigo=codigo_pres)
            if hasattr(pres, 'venta') and pres.venta is not None:
                return JsonResponse({'ok': False, 'error': 'Este presupuesto ya es una venta'})
            codigo_venta = f"VEN-{uuid.uuid4().hex[:4].upper()}"
            subtotal_prod = float(pres.subtotal or 0)
            coloc = float(pres.colocacion or 0)
            total_orig = float(pres.total or 0)
            if subtotal_prod <= 0 and total_orig > 0:
                subtotal_prod = total_orig - coloc
            descuento_monto = round(subtotal_prod * (descuento_pct / 100), 2)
            total_final = round((subtotal_prod - descuento_monto) + coloc, 2)
            _tiene_vendedor = any(f.name == 'vendedor' for f in Venta._meta.get_fields())
            _kwargs_v = {'vendedor': vendedor} if _tiene_vendedor else {}
            _nombres_venta = [f.name for f in Venta._meta.get_fields()]
            if 'total_original' in _nombres_venta:
                _kwargs_v['total_original'] = total_orig
            if 'subtotal_productos' in _nombres_venta:
                _kwargs_v['subtotal_productos'] = subtotal_prod
            if 'descuento_porcentaje' in _nombres_venta:
                _kwargs_v['descuento_porcentaje'] = descuento_pct
            if 'descuento_monto' in _nombres_venta:
                _kwargs_v['descuento_monto'] = descuento_monto
            venta = Venta.objects.create(codigo=codigo_venta, presupuesto=pres, cliente=pres.cliente, vehiculo=pres.vehiculo, colocacion=pres.colocacion, total=total_final, forma_pago=forma_pago, **_kwargs_v)
            for item in pres.items.all():
                prod = item.producto
                ItemVenta.objects.create(venta=venta, producto=prod, cantidad=item.cantidad, precio=float(item.precio or item.precio_unitario or prod.precio))
                prod.stock = max(0, prod.stock - item.cantidad)
                prod.save()
            venta.stock_descontado = True
            venta.save()
            if _es_fiado(forma_pago):
                _crear_cuenta_fiado(venta)
                _log_accion(request, f"Convirtio presupuesto {pres.codigo} a venta FIADO {codigo_venta} total {venta.total} vendedor {vendedor} - NO entra a caja hasta que pague")
            else:
                MovimientoCaja.objects.create(tipo='INGRESO', concepto=f"Venta {codigo_venta} - {pres.cliente.nombre}" + (f" - Desc {descuento_pct}% (-${descuento_monto:,.0f})" if descuento_pct > 0 else ""), monto=venta.total, forma_pago=forma_pago, venta=venta)
                _log_accion(request, f"Convirtio presupuesto {pres.codigo} a venta {codigo_venta} total orig {total_orig} desc {descuento_pct}% (-{descuento_monto}) final {venta.total} vendedor {vendedor}")
            return JsonResponse({'ok': True, 'codigo_venta': codigo_venta, 'total_final': total_final, 'descuento_porcentaje': descuento_pct, 'descuento_monto': descuento_monto, 'es_fiado': _es_fiado(forma_pago)})
        except Presupuesto.DoesNotExist:
            return JsonResponse({'ok': False, 'error': 'Presupuesto no encontrado'})
        except Exception as e:
            import traceback; traceback.print_exc()
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False})

@login_required
@csrf_exempt
def api_venta_directa(request):
    if request.method!= 'POST':
        return JsonResponse({'ok': False})
    try:
        data = json.loads(request.body)
        cliente_nombre = data.get('cliente_nombre','').strip()
        if not cliente_nombre:
            return JsonResponse({'ok': False, 'error': 'Falta cliente'})
        cliente, _ = Cliente.objects.get_or_create(nombre=cliente_nombre, defaults={'telefono': data.get('telefono',''), 'vehiculo_anio': data.get('vehiculo','')})
        codigo = f"VEN-{uuid.uuid4().hex[:4].upper()}"
        colocacion = float(data.get('colocacion',0) or 0)
        subtotal_productos = float(data.get('subtotal_productos',0) or 0)
        descuento_porcentaje = float(data.get('descuento_porcentaje',0) or 0)
        descuento_monto = float(data.get('descuento_monto',0) or 0)
        total_original = float(data.get('total_original',0) or data.get('total',0) or 0)
        total_final = float(data.get('total',0) or 0)
        forma_pago = data.get('forma_pago','EFECTIVO')
        vendedor_raw = str(data.get('vendedor','HALCON') or 'HALCON').strip().upper()
        if vendedor_raw in ['HALCON EQUIPAMIENTOS', 'HALCON', 'HALCÓN', 'HALCÓN EQUIPAMIENTOS']:
            vendedor = 'HALCON'
        elif vendedor_raw in ['ELECTROMECÁNICA DIAZ', 'ELECTROMECANICA DIAZ', 'DIAZ', 'ELECTROMECANICA']:
            vendedor = 'DIAZ'
        else:
            vendedor = 'HALCON'
        _tiene_vendedor = any(f.name == 'vendedor' for f in Venta._meta.get_fields())
        _kwargs_v = {'vendedor': vendedor} if _tiene_vendedor else {}
        venta = Venta.objects.create(
            codigo=codigo,
            cliente=cliente,
            vehiculo=data.get('vehiculo',''),
            colocacion=colocacion,
            total=total_final,
            total_original=total_original if total_original else total_final,
            subtotal_productos=subtotal_productos,
            descuento_porcentaje=descuento_porcentaje,
            descuento_monto=descuento_monto,
            forma_pago=forma_pago,
            es_directa=True,
            stock_descontado=True,
            **_kwargs_v
        )
        for it in data.get('items',[]):
            if it.get('es_manual'):
                ItemVenta.objects.create(
                    venta=venta,
                    producto=None,
                    es_manual=True,
                    nombre_manual=str(it.get('nombre_manual','MANUAL')).strip()[:250],
                    cantidad=int(it.get('cantidad',1)),
                    precio=float(it.get('precio',0))
                )
            else:
                try:
                    prod = Producto.objects.get(id=it['id'])
                    ItemVenta.objects.create(venta=venta, producto=prod, es_manual=False, nombre_manual="", cantidad=int(it['cantidad']), precio=float(it.get('precio', prod.precio)))
                    prod.stock = max(0, prod.stock - int(it['cantidad']))
                    prod.save()
                except Producto.DoesNotExist:
                    ItemVenta.objects.create(
                        venta=venta,
                        producto=None,
                        es_manual=True,
                        nombre_manual=str(it.get('nombre','MANUAL')).strip()[:250],
                        cantidad=int(it.get('cantidad',1)),
                        precio=float(it.get('precio',0))
                    )
        if _es_fiado(forma_pago):
            _crear_cuenta_fiado(venta)
            _log_accion(request, f"Venta directa FIADO {codigo} cliente {cliente.nombre} total {venta.total} vendedor {vendedor} - NO entra a caja hasta que pague")
        else:
            MovimientoCaja.objects.create(tipo='INGRESO', concepto=f"Venta Directa {codigo} - {cliente.nombre}", monto=venta.total, forma_pago=venta.forma_pago, venta=venta)
            _log_accion(request, f"Venta directa {codigo} cliente {cliente.nombre} total {venta.total} vendedor {vendedor} desc {descuento_porcentaje}% (-{descuento_monto})")
        try:
            import json as _json
            _log_path = '/tmp/ventas_incremental.jsonl'
            with open(_log_path, 'a', encoding='utf-8') as _f:
                _f.write(_json.dumps({
                    'fecha': timezone.now().isoformat(),
                    'codigo': codigo,
                    'cliente': cliente.nombre,
                    'total': float(venta.total),
                    'forma_pago': venta.forma_pago
                }) + "\n")
            if Venta.objects.count() % 5 == 0:
                from django.core import management as _mgmt
                _mgmt.call_command('backup_postgres', tipo='VENTA')
        except Exception as _e:
            print(f"Backup hook error: {_e}")
        return JsonResponse({'ok': True, 'codigo': codigo, 'es_fiado': _es_fiado(forma_pago)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_caja_movimiento(request):
    if request.method == 'POST':
        try:
            d = json.loads(request.body)
            MovimientoCaja.objects.create(tipo=d['tipo'], concepto=d['concepto'], monto=float(d['monto']), forma_pago=d.get('forma_pago','EFECTIVO'), nota=d.get('nota',''))
            return JsonResponse({'ok': True})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False})

@login_required
def api_caja_lista(request):
    movs = MovimientoCaja.objects.order_by('-fecha')[:100]
    data = [{'id': m.id, 'fecha': m.fecha.strftime('%d/%m %H:%M'), 'tipo': m.tipo, 'concepto': m.concepto, 'monto': float(m.monto), 'forma_pago': m.forma_pago} for m in movs]
    return JsonResponse(data, safe=False)

@login_required
def pdf_presupuesto(request, codigo):
    pres = Presupuesto.objects.select_related('cliente').prefetch_related('items__producto').get(codigo=codigo)
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{codigo}.pdf"'
    p = canvas.Canvas(response, pagesize=A4)
    w, h = A4
    d = DATOS_EMPRESA
    p.setFillColorRGB(0.08,0.08,0.08)
    p.rect(0, h-120, w, 120, fill=1, stroke=0)
    try:
        logo_path = os.path.join(settings.BASE_DIR, 'equipamientos', 'static', 'logo_halcon_circular.png')
        if os.path.exists(logo_path):
            p.drawImage(ImageReader(logo_path), 35, h-95, width=65, height=65, mask='auto')
    except: pass
    p.setFillColorRGB(1,1,1)
    p.setFont("Helvetica-Bold", 16)
    p.drawString(115, h-38, "HALCÓN EQUIPAMIENTOS")
    p.setFont("Helvetica", 9)
    p.setFillColorRGB(0.9,0.9,0.9)
    p.drawString(115, h-52, f"{d['direccion']}")
    p.drawString(115, h-64, f"WhatsApp: {d['whatsapp']}")
    p.drawString(115, h-76, f"Instagram: @{d['instagram']}")
    p.setFillColorRGB(1,0.84,0)
    p.setFont("Helvetica-Bold", 11)
    p.drawRightString(w-35, h-40, "PRESUPUESTO")
    p.setFillColorRGB(1,1,1)
    p.setFont("Helvetica-Bold", 15)
    p.drawRightString(w-35, h-56, f"{pres.codigo}")
    p.setFont("Helvetica", 9)
    p.setFillColorRGB(0.8,0.8,0.8)
    p.drawRightString(w-35, h-70, f"{pres.creado.strftime('%d/%m/%Y')} - Validez {d['validez']}")
    p.setFillColorRGB(0.13,0.13,0.13)
    p.roundRect(40, h-185, w-80, 55, 10, fill=1, stroke=0)
    p.setFillColorRGB(1,0.55,0)
    p.rect(40, h-185, 4, 55, fill=1, stroke=0)
    p.setFillColorRGB(1,1,1)
    p.setFont("Helvetica-Bold", 11)
    p.drawString(60, h-160, f"CLIENTE: {pres.cliente.nombre.upper()}")
    p.setFont("Helvetica", 9.5)
    p.drawString(60, h-175, f"Tel: {pres.cliente.telefono} | Vehículo: {pres.vehiculo}")
    y = h-225
    p.setFillColorRGB(1,0.84,0)
    p.rect(40, y-6, w-80, 22, fill=1, stroke=0)
    p.setFillColorRGB(0,0,0)
    p.setFont("Helvetica-Bold", 9)
    p.drawString(45, y+2, "CODIGO")
    p.drawString(120, y+2, "PRODUCTO")
    p.drawString(380, y+2, "CANT")
    p.drawString(420, y+2, "P.UNIT")
    p.drawString(490, y+2, "SUBTOTAL")
    y -= 25
    for idx, it in enumerate(pres.items.all()):
        if y < 150:
            p.showPage()
            y = h-50
        if idx % 2 == 0:
            p.setFillColorRGB(0.96,0.96,0.96)
            p.rect(40, y-4, w-80, 16, fill=1, stroke=0)
        p.setFillColorRGB(0,0,0)
        p.setFont("Helvetica", 9)
        nombre = it.producto.nombre[:52]
        precio_u = getattr(it, 'precio_unitario', None) or getattr(it, 'precio', 0)
        p.drawString(45, y, it.producto.codigo[:14])
        p.drawString(120, y, nombre)
        p.drawCentredString(390, y, str(it.cantidad))
        p.drawRightString(460, y, f"${float(precio_u):,.0f}")
        p.drawRightString(560, y, f"${float(it.cantidad*precio_u):,.0f}")
        y -= 16
    y -= 12
    p.setStrokeColorRGB(0.8,0.8,0.8)
    p.line(340, y, w-40, y)
    y -= 18
    p.setFont("Helvetica", 10)
    p.setFillColorRGB(0,0,0)
    p.drawRightString(460, y, "Subtotal:")
    p.drawRightString(560, y, f"${float(pres.subtotal):,.0f}")
    y -= 16
    p.drawRightString(460, y, "Mano de obra / Instalación:")
    p.drawRightString(560, y, f"${float(pres.colocacion):,.0f}")
    y -= 26
    p.setFillColorRGB(1,0.84,0)
    p.roundRect(360, y-8, 200, 30, 8, fill=1, stroke=0)
    p.setFillColorRGB(0,0,0)
    p.setFont("Helvetica-Bold", 12)
    p.drawRightString(550, y, f"TOTAL: ${float(pres.total):,.0f}")
    y -= 45
    p.setFillColorRGB(0.08,0.08,0.08)
    p.setFont("Helvetica-Bold", 9)
    p.drawString(40, y, f"Condiciones: {d['condiciones']}")
    y -= 14
    p.setFont("Helvetica", 8.5)
    p.setFillColorRGB(0.3,0.3,0.3)
    p.drawString(40, y, f"Alias: {d['alias']} | {d['direccion']}")
    p.setFont("Helvetica-Bold", 8)
    p.setFillColorRGB(0.5,0.5,0.5)
    p.drawCentredString(w/2, 40, d['footer'])
    p.showPage()
    p.save()
    return response

@login_required
@csrf_exempt
def api_crear_lista(request):
    if request.method == 'POST':
        try:
            d = json.loads(request.body)
            nombre = d.get('nombre','').strip()
            if not nombre:
                return JsonResponse({'ok': False, 'error': 'Nombre vacío'})
            if ListaPrecio.objects.filter(nombre__iexact=nombre).exists():
                return JsonResponse({'ok': False, 'error': f'Ya existe una lista llamada {nombre}'})
            lista = ListaPrecio.objects.create(nombre=nombre, porcentaje=0, activa=True)
            return JsonResponse({'ok': True, 'id': lista.id, 'nombre': lista.nombre})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False, 'error': 'Método no permitido'})

def _limpiar_precio_br(valor):
    if valor is None: return 0
    s = str(valor).strip()
    if not s: return 0
    s = s.replace("R$", "").replace("$", "").strip()
    if "," in s and "." in s: s = s.replace(".", "").replace(",", ".")
    elif "," in s: s = s.replace(",", ".")
    try: return float(s)
    except: return 0

@login_required
@csrf_exempt
def api_eliminar_item_lista(request):
    if request.method == 'POST':
        try:
            d = json.loads(request.body)
            item_id = d.get('item_id')
            if not item_id:
                return JsonResponse({'ok': False, 'error': 'Falta item_id'})
            ItemListaPrecio.objects.filter(id=item_id).delete()
            return JsonResponse({'ok': True})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})

@login_required
@csrf_exempt
def api_limpiar_duplicados_lista(request):
    if request.method == 'POST':
        try:
            d = json.loads(request.body)
            lista_id = d.get('lista_id')
            lista = ListaPrecio.objects.get(id=lista_id)
            vistos = {}
            eliminados = 0
            for item in lista.items.select_related('producto').order_by('-id'):
                codigo = item.producto.codigo.strip().upper()
                if codigo in vistos:
                    item.delete()
                    eliminados += 1
                else:
                    vistos[codigo] = True
            return JsonResponse({'ok': True, 'eliminados': eliminados, 'quedan': len(vistos)})
        except Exception as e:
            import traceback; traceback.print_exc()
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})

@login_required
@csrf_exempt
def api_actualizar_stock(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        producto_id = d.get('producto_id')
        stock = int(d.get('stock', 0))
        if stock < 0:
            stock = 0
        prod = Producto.objects.get(id=producto_id)
        viejo = prod.stock
        prod.stock = stock
        try:
            prod.fecha_ultimo_cambio_stock = timezone.now()
        except:
            pass
        prod.save()
        try:
            from .models import ProductoHistorial
            ProductoHistorial.objects.create(
                producto=prod,
                codigo=prod.codigo,
                nombre=prod.nombre,
                campo='STOCK',
                valor_viejo=str(viejo),
                valor_nuevo=str(stock),
                usuario=request.user.username if request.user.is_authenticated else 'cliente',
                ip=request.META.get('REMOTE_ADDR','')
            )
        except Exception as e:
            print(f"Error historial stock: {e}")
        _log_accion(request, f"Actualizo stock {prod.codigo}: {viejo}->{stock}")
        return JsonResponse({'ok': True, 'stock': prod.stock})
    except Producto.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Producto no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_sincronizar_categorias(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        actualizados = 0
        for lista in ListaPrecio.objects.prefetch_related('items__producto').all():
            nombre_base = lista.nombre.split(' - ')[0].strip().upper()
            if not nombre_base or nombre_base == 'OTRO':
                continue
            for item in lista.items.select_related('producto').all():
                prod = item.producto
                if (prod.categoria or '').upper() == 'OTRO' or not prod.categoria:
                    prod.categoria = nombre_base
                    prod.save()
                    actualizados += 1
        return JsonResponse({'ok': True, 'actualizados': actualizados})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_importar_lista_excel(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        try:
            from django.core import management
            from .models import BackupAutomatico
            from django.utils import timezone
            from datetime import timedelta
            ultimo_backup = BackupAutomatico.objects.order_by('-fecha').first()
            if not ultimo_backup or (timezone.now() - ultimo_backup.fecha) > timedelta(minutes=10):
                management.call_command('backup_postgres', tipo='MANUAL')
                print("✅ Backup automático antes de importar Excel creado")
        except Exception as e:
            print(f"⚠️ Backup automático falló pero seguimos con import: {e}")
        if request.content_type == 'application/json':
            data = json.loads(request.body)
            items = data.get('items', [])
            lista_id = data.get('lista_id')
            nombre_nueva = data.get('nombre_nueva','').strip()
            if len(items) == 0:
                return JsonResponse({'ok': False, 'error': 'El Excel está vacío - 0 productos. Importación bloqueada para proteger tus datos. Verificá el archivo.'})
            if lista_id != 'nueva':
                try:
                    lista_existente = ListaPrecio.objects.get(id=lista_id)
                    if lista_existente.items.count() > 50 and len(items) < 5:
                        return JsonResponse({'ok': False, 'error': f'El Excel tiene solo {len(items)} productos pero la lista {lista_existente.nombre} tiene {lista_existente.items.count()} productos. ¿Estás seguro? Si sí, importá de nuevo con más de 5 productos o vaciá la lista primero manualmente.'})
                except:
                    pass
            if lista_id == 'nueva':
                if not nombre_nueva:
                    return JsonResponse({'ok': False, 'error': 'Falta nombre de lista'})
                lista, _ = ListaPrecio.objects.get_or_create(nombre__iexact=nombre_nueva, defaults={'nombre': nombre_nueva})
            else:
                lista = ListaPrecio.objects.get(id=lista_id)
            nombre_base = lista.nombre.split(' - ')[0].strip().upper() or 'OTRO'
            creados = 0
            actualizados = 0
            for row in items:
                codigo = str(row.get('codigo','')).strip().upper()
                if codigo.endswith('.0'): codigo = codigo[:-2]
                nombre = str(row.get('nombre','')).strip() or codigo
                try: precio = float(row.get('precio',0) or 0)
                except: precio = 0
                if not codigo or precio <= 0: continue
                prod, created = Producto.objects.get_or_create(codigo=codigo, defaults={'nombre': nombre, 'precio': precio, 'stock': 0, 'categoria': nombre_base})
                if created:
                    creados += 1
                else:
                    if (prod.categoria or '').upper() == 'OTRO' or not prod.categoria:
                        prod.categoria = nombre_base
                        prod.save()
                    actualizados += 1
                ItemListaPrecio.objects.update_or_create(lista=lista, producto=prod, defaults={'precio': precio})
            _log_accion(request, f"Importo {len(items)} a lista {lista.nombre}: creados {creados} actualizados {actualizados} - BACKUP AUTOMÁTICO + BLINDADO")
            return JsonResponse({'ok': True, 'lista_nombre': lista.nombre, 'creados': creados, 'actualizados': actualizados, 'total_lista': lista.items.count(), 'categoria_usada': nombre_base})
        import openpyxl
        lista_id = request.POST.get('lista_id')
        archivo = request.FILES.get('archivo')
        if not lista_id or not archivo:
            return JsonResponse({'ok': False, 'error': 'Falta lista o archivo'})
        lista = ListaPrecio.objects.get(id=lista_id)
        nombre_base = lista.nombre.split(' - ')[0].strip().upper() or 'OTRO'
        wb = openpyxl.load_workbook(archivo)
        ws = wb.active
        filas_validas = 0
        for row in ws.iter_rows(min_row=2, values_only=True):
            if row and row[0] and row[2]:
                try:
                    precio = _limpiar_precio_br(row[2])
                    if precio > 0:
                        filas_validas += 1
                except:
                    pass
        if filas_validas == 0:
            return JsonResponse({'ok': False, 'error': 'El Excel está vacío o no tiene precios válidos - 0 productos. Importación bloqueada para proteger tus datos.'})
        if lista.items.count() > 50 and filas_validas < 5:
            return JsonResponse({'ok': False, 'error': f'El Excel tiene solo {filas_validas} productos pero la lista {lista.nombre} tiene {lista.items.count()} productos. Importación bloqueada por seguridad.'})
        count = 0
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]: continue
            codigo = str(row[0]).strip()
            if codigo.endswith('.0'): codigo = codigo[:-2]
            nombre = str(row[1]).strip() if len(row) > 1 and row[1] else codigo
            precio = _limpiar_precio_br(row[2]) if len(row) > 2 else 0
            if precio <= 0: continue
            prod, _ = Producto.objects.get_or_create(codigo=codigo, defaults={'nombre': nombre, 'precio': precio, 'stock': 0, 'categoria': nombre_base})
            if (prod.categoria or '').upper() == 'OTRO' or not prod.categoria:
                if prod.categoria != nombre_base:
                    prod.categoria = nombre_base
                    prod.save()
            ItemListaPrecio.objects.update_or_create(lista=lista, producto=prod, defaults={'precio': precio})
            count += 1
        _log_accion(request, f"Importo Excel a {lista.nombre}: {count} - BACKUP AUTOMÁTICO + BLINDADO")
        return JsonResponse({'ok': True, 'importados': count, 'categoria_usada': nombre_base})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_exportar_lista_excel(request):
    try:
        import openpyxl
        from io import BytesIO
        lista_id = request.GET.get('lista_id')
        lista = ListaPrecio.objects.get(id=lista_id)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = lista.nombre[:30]
        ws.append(["CODIGO", "NOMBRE", "PRECIO", "STOCK"])
        for item in lista.items.select_related('producto').all():
            ws.append([item.producto.codigo, item.producto.nombre, float(item.precio), item.producto.stock])
        bio = BytesIO()
        wb.save(bio)
        bio.seek(0)
        response = HttpResponse(bio.read(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="{lista.nombre}.xlsx"'
        return response
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_cambiar_password(request):
    if request.method == 'POST':
        try:
            d = json.loads(request.body)
            from django.contrib.auth.models import User
            user = User.objects.get(username='cliente')
            user.set_password(d.get('nueva', 'halcon123'))
            user.save()
            return JsonResponse({'ok': True})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)})
    return JsonResponse({'ok': False})

@login_required
@csrf_exempt
def api_eliminar_producto(request, producto_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        producto = Producto.objects.get(id=producto_id)
        tiene_ventas = ItemVenta.objects.filter(producto=producto).exists()
        tiene_presup = ItemPresupuesto.objects.filter(producto=producto).exists()
        if tiene_ventas or tiene_presup:
            return JsonResponse({'ok': False, 'error': f'No se puede borrar {producto.codigo} porque tiene ventas/presupuestos. Borra primero esos comprobantes.'})
        codigo = producto.codigo
        ItemListaPrecio.objects.filter(producto=producto).delete()
        producto.delete()
        _log_accion(request, f"Elimino producto {codigo}")
        return JsonResponse({'ok': True, 'codigo': codigo, 'borrado': True})
    except Producto.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Producto no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_limpiar_duplicados_global(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        borrados = 0
        for p in Producto.objects.filter(codigo__endswith='.0'):
            base = p.codigo[:-2]
            orig = Producto.objects.filter(codigo__iexact=base).exclude(id=p.id).first()
            if orig:
                if not ItemVenta.objects.filter(producto=p).exists() and not ItemPresupuesto.objects.filter(producto=p).exists():
                    orig.stock = (orig.stock or 0) + (p.stock or 0)
                    orig.save()
                    ItemListaPrecio.objects.filter(producto=p).delete()
                    p.delete()
                    borrados += 1
            else:
                p.codigo = base
                if getattr(p, 'barcode', '') and str(p.barcode).endswith('.0'):
                    p.barcode = str(p.barcode)[:-2]
                p.save()
        _log_accion(request, f"Limpio duplicados .0: {borrados}")
        return JsonResponse({'ok': True, 'borrados': borrados})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_producto_reactivar(request):
    return JsonResponse({'ok': False, 'error': 'Función desactivada en versión original'})

@login_required
@csrf_exempt
def api_eliminar_venta(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        data = json.loads(request.body)
        venta_id = data.get('venta_id') or data.get('id')
        if not venta_id:
            return JsonResponse({'ok': False, 'error': 'Falta venta_id'})
        try:
            venta = Venta.objects.select_related('cliente').get(id=venta_id)
        except Venta.DoesNotExist:
            return JsonResponse({'ok': False, 'error': 'Venta no existe'})
        with transaction.atomic():
            cuenta_fiado = CuentaFiado.objects.filter(venta=venta).first()
            pagos_fiado = []
            caja_fiado_borrada = 0
            if cuenta_fiado:
                pagos_fiado = list(PagoFiado.objects.select_related('movimiento_caja').filter(cuenta=cuenta_fiado))
                for pago in pagos_fiado:
                    mov = getattr(pago, 'movimiento_caja', None)
                    if mov:
                        caja_fiado_borrada += 1
                        mov.delete()
                    pago.delete()
            items = list(ItemVenta.objects.select_related('producto').filter(venta=venta))
            productos_devueltos = []
            for it in items:
                if it.es_manual or not it.producto:
                    productos_devueltos.append(f"MANUAL {it.nombre_manual} x{it.cantidad} (sin stock)")
                    continue
                prod = it.producto
                prod.stock = (prod.stock or 0) + (it.cantidad or 0)
                prod.save()
                productos_devueltos.append(f"{prod.codigo} x{it.cantidad}")
            qs_caja = MovimientoCaja.objects.filter(Q(venta=venta) | Q(concepto__icontains=venta.codigo))
            caja_borrados = qs_caja.count()
            qs_caja.delete()
            if cuenta_fiado:
                cuenta_fiado.delete()
            codigo_borrado = venta.codigo
            total_borrado = float(venta.total)
            cliente_nombre = venta.cliente.nombre
            venta.delete()
            _log_accion(request, f"Elimino venta {codigo_borrado} cliente {cliente_nombre} total {total_borrado} devolvio {productos_devueltos} caja borrados {caja_borrados} pagos fiado borrados {len(pagos_fiado)} caja fiado borrada {caja_fiado_borrada}")
        return JsonResponse({
            'ok': True,
            'codigo': codigo_borrado,
            'total': total_borrado,
            'cliente': cliente_nombre,
            'productos': productos_devueltos,
            'caja_borrados': caja_borrados,
            'pagos_fiado_borrados': len(pagos_fiado),
            'mensaje': f"Venta {codigo_borrado} eliminada. Stock devuelto: {', '.join(productos_devueltos)}. Caja descontada y fiado borrado."
        })
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_eliminar_presupuesto(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        data = json.loads(request.body)
        codigo = str(data.get('codigo') or data.get('codigo_presupuesto') or '').strip().upper()
        if not codigo:
            return JsonResponse({'ok': False, 'error': 'Falta codigo de presupuesto'})
        try:
            pres = Presupuesto.objects.select_related('cliente').get(codigo=codigo)
        except Presupuesto.DoesNotExist:
            return JsonResponse({'ok': False, 'error': f'Presupuesto {codigo} no existe'})
        if Venta.objects.filter(presupuesto=pres).exists():
            venta = Venta.objects.filter(presupuesto=pres).first()
            return JsonResponse({'ok': False, 'error': f'No se puede borrar {codigo} porque ya es la venta {venta.codigo}. Borra primero la venta si queres borrarlo.'})
        if hasattr(pres, 'venta') and pres.venta is not None:
            return JsonResponse({'ok': False, 'error': f'No se puede borrar {codigo} porque ya es la venta {pres.venta.codigo}.'})
        with transaction.atomic():
            cliente_nombre = pres.cliente.nombre if pres.cliente else ''
            total_borrado = float(pres.total or 0)
            cant_items = ItemPresupuesto.objects.filter(presupuesto=pres).count()
            ItemPresupuesto.objects.filter(presupuesto=pres).delete()
            pres.delete()
            _log_accion(request, f"Elimino presupuesto {codigo} cliente {cliente_nombre} total {total_borrado} items {cant_items}")
        return JsonResponse({'ok': True, 'codigo': codigo, 'cliente': cliente_nombre, 'total': total_borrado, 'items': cant_items})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_aplicar_suba_categoria(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        data = json.loads(request.body)
        categoria = str(data.get('categoria','')).strip()
        try:
            porcentaje = float(data.get('porcentaje',0))
        except:
            porcentaje=0
        if not categoria:
            return JsonResponse({'ok': False, 'error': 'Falta categoria'})
        if porcentaje == 0:
            return JsonResponse({'ok': False, 'error': 'Porcentaje 0'})
        factor = 1 + (porcentaje/100.0)
        productos = Producto.objects.filter(categoria__iexact=categoria)
        actualizados=0
        for p in productos:
            viejo=float(p.precio or 0)
            nuevo=round(viejo*factor,2)
            if nuevo<=0: continue
            p.precio=nuevo
            try:
                p.fecha_ultimo_cambio_precio = timezone.now()
            except:
                pass
            p.save()
            actualizados+=1
        _log_accion(request, f"Aplico suba {porcentaje}% a categoria {categoria}: {actualizados} productos")
        return JsonResponse({'ok': True, 'actualizados': actualizados, 'categoria': categoria, 'porcentaje': porcentaje})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_actualizar_precio(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        pid = d.get('producto_id')
        try:
            nuevo = float(d.get('precio',0))
        except:
            nuevo=0
        if not pid or nuevo<=0:
            return JsonResponse({'ok': False, 'error': 'Datos invalidos'})
        prod = Producto.objects.get(id=pid)
        viejo = float(prod.precio)
        prod.precio = nuevo
        try:
            prod.fecha_ultimo_cambio_precio = timezone.now()
        except:
            pass
        prod.save()
        try:
            from .models import ProductoHistorial
            ProductoHistorial.objects.create(
                producto=prod,
                codigo=prod.codigo,
                nombre=prod.nombre,
                campo='PRECIO',
                valor_viejo=str(viejo),
                valor_nuevo=str(nuevo),
                usuario=request.user.username if request.user.is_authenticated else 'cliente',
                ip=request.META.get('REMOTE_ADDR','')
            )
        except Exception as e:
            print(f"Error historial: {e}")
        _log_accion(request, f"Cambio precio directo {prod.codigo} {viejo} -> {nuevo}")
        try:
            from .models import ProductoHistorial
            if ProductoHistorial.objects.filter(campo='PRECIO').count() % 10 == 0:
                from django.core import management
                management.call_command('backup_postgres', tipo='PRECIO')
        except:
            pass
        return JsonResponse({'ok': True, 'precio': float(prod.precio), 'id': prod.id})
    except Producto.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Producto no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_renombrar_lista(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        lista_id = d.get('lista_id')
        nuevo_nombre = str(d.get('nuevo_nombre','')).strip()
        actualizar_productos = d.get('actualizar_productos', True)
        if not lista_id or not nuevo_nombre:
            return JsonResponse({'ok': False, 'error': 'Falta lista_id o nuevo_nombre'})
        if len(nuevo_nombre) < 3:
            return JsonResponse({'ok': False, 'error': 'Nombre muy corto'})
        lista = ListaPrecio.objects.get(id=lista_id)
        viejo_nombre = lista.nombre
        viejo_base = viejo_nombre.split(' - ')[0].strip().upper()
        nuevo_base = nuevo_nombre.split(' - ')[0].strip().upper() or nuevo_nombre.strip().upper()
        if ListaPrecio.objects.filter(nombre__iexact=nuevo_nombre).exclude(id=lista_id).exists():
            return JsonResponse({'ok': False, 'error': f'Ya existe una lista llamada {nuevo_nombre}'})
        lista.nombre = nuevo_nombre
        lista.save()
        actualizados = 0
        if actualizar_productos:
            qs_productos_lista = Producto.objects.filter(id__in=lista.items.values_list('producto_id', flat=True))
            for p in qs_productos_lista:
                cat_actual = (p.categoria or '').upper()
                if cat_actual == viejo_base or cat_actual == 'OTRO' or not cat_actual:
                    p.categoria = nuevo_base
                    p.save()
                    actualizados += 1
                elif cat_actual != nuevo_base:
                    otras_listas = ItemListaPrecio.objects.filter(producto=p).exclude(lista=lista).count()
                    if otras_listas == 0:
                        p.categoria = nuevo_base
                        p.save()
                        actualizados += 1
        _log_accion(request, f"Renombro lista {viejo_nombre} -> {nuevo_nombre} - Productos actualizados: {actualizados}")
        return JsonResponse({'ok': True, 'viejo_nombre': viejo_nombre, 'nuevo_nombre': nuevo_nombre, 'actualizados': actualizados, 'nuevo_base': nuevo_base})
    except ListaPrecio.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Lista no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

import json, os, gzip, io
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.core import management
from .models import Producto, Venta, Cliente, MovimientoCaja

@login_required
@csrf_exempt
def api_backup_manual(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        management.call_command('backup_postgres', tipo='MANUAL')
        return JsonResponse({'ok': True, 'mensaje': 'Backup manual creado'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
def api_backup_listar(request):
    try:
        from .models import BackupAutomatico
        backups = BackupAutomatico.objects.order_by('-fecha')[:50]
        data = [{'id': b.id, 'fecha': b.fecha.strftime('%d/%m/%Y %H:%M'), 'tipo': b.tipo, 'archivo': b.archivo_nombre, 'ventas': b.cantidad_ventas, 'productos': b.cantidad_productos, 'tamano_kb': round(b.tamano_kb,1), 'estado': b.estado} for b in backups]
        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse([], safe=False)

@login_required
def api_backup_descargar(request, backup_id):
    try:
        from .models import BackupAutomatico
        b = BackupAutomatico.objects.get(id=backup_id)
        response = HttpResponse(b.archivo_json, content_type='application/json')
        response['Content-Disposition'] = f'attachment; filename="{b.archivo_nombre}.json"'
        return response
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_backup_restaurar(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        data = json.loads(request.body)
        backup_id = data.get('backup_id')
        from .models import BackupAutomatico
        b = BackupAutomatico.objects.get(id=backup_id)
        backup_data = json.loads(b.archivo_json)
        if Venta.objects.count() > 0 and not data.get('forzar'):
            return JsonResponse({'ok': False, 'error': 'Ya hay ventas, usa forzar=true si queres pisar', 'ventas_actuales': Venta.objects.count()})
        return JsonResponse({'ok': True, 'mensaje': f'Backup {b.archivo_nombre} listo para restaurar manualmente, contiene {b.cantidad_ventas} ventas'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
def pdf_ventas_mes(request, mes):
    try:
        try:
            year, month = map(int, str(mes).split('-'))
            if not (1 <= month <= 12):
                raise ValueError("mes")
        except Exception:
            return JsonResponse({'ok': False, 'error': 'Mes invalido, usa YYYY-MM'}, status=400)
        ventas = list(Venta.objects.select_related('cliente').filter(fecha_venta__year=year, fecha_venta__month=month).order_by('fecha_venta'))
        def _vend(v):
            return getattr(v, 'vendedor', None) or ''
        def _tot(v):
            try:
                return float(v.total or 0)
            except Exception:
                return 0
        total_mes = sum(_tot(v) for v in ventas)
        count = len(ventas)
        total_halcon = sum(_tot(v) for v in ventas if _vend(v) == 'HALCON')
        total_diaz = sum(_tot(v) for v in ventas if _vend(v) == 'DIAZ')
        total_sin = total_mes - total_halcon - total_diaz
        total_efectivo = sum(_tot(v) for v in ventas if getattr(v, 'forma_pago', '') == 'EFECTIVO')
        total_transfer = sum(_tot(v) for v in ventas if getattr(v, 'forma_pago', '') == 'TRANSFERENCIA')
        total_otros = total_mes - total_efectivo - total_transfer
        meses_nombres = ['', 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
        mes_nombre = meses_nombres[month]
        response = HttpResponse(content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="Ventas_{mes}.pdf"'
        p = canvas.Canvas(response, pagesize=A4)
        w, h = A4
        d = DATOS_EMPRESA
        p.setFillColorRGB(0.08, 0.08, 0.08)
        p.rect(0, h-120, w, 120, fill=1, stroke=0)
        try:
            logo_path = os.path.join(settings.BASE_DIR, 'equipamientos', 'static', 'logo_halcon_circular.png')
            if os.path.exists(logo_path):
                p.drawImage(ImageReader(logo_path), 35, h-95, width=65, height=65, mask='auto')
        except Exception:
            pass
        p.setFillColorRGB(1, 1, 1)
        p.setFont("Helvetica-Bold", 16)
        p.drawString(115, h-38, "HALCON EQUIPAMIENTOS")
        p.setFont("Helvetica", 9)
        p.setFillColorRGB(0.9, 0.9, 0.9)
        p.drawString(115, h-52, str(d.get('direccion', '')))
        p.drawString(115, h-64, f"WhatsApp: {d.get('whatsapp', '')}")
        p.drawString(115, h-76, f"Instagram: @{d.get('instagram', '')}")
        p.setFillColorRGB(1, 0.84, 0)
        p.setFont("Helvetica-Bold", 11)
        p.drawRightString(w-35, h-40, "VENTAS DEL MES")
        p.setFillColorRGB(1, 1, 1)
        p.setFont("Helvetica-Bold", 14)
        p.drawRightString(w-35, h-56, f"{mes_nombre} {year}")
        p.setFont("Helvetica", 9)
        p.setFillColorRGB(0.8, 0.8, 0.8)
        p.drawRightString(w-35, h-70, f"{count} ventas - Generado {timezone.now().strftime('%d/%m/%Y %H:%M')}")
        y = h-160
        p.setFillColorRGB(1, 0.84, 0)
        p.roundRect(40, y-8, w-80, 62, 10, fill=1, stroke=0)
        p.setFillColorRGB(0, 0, 0)
        p.setFont("Helvetica-Bold", 12)
        p.drawString(55, y+32, f"TOTAL DEL MES: ${total_mes:,.2f}")
        p.setFont("Helvetica", 9)
        p.drawString(55, y+14, f"Efectivo: ${total_efectivo:,.0f}  |  Transferencia: ${total_transfer:,.0f}  |  Otros: ${total_otros:,.0f}")
        p.drawString(55, y, f"Halcon Equip.: ${total_halcon:,.0f}  |  Elect. Diaz: ${total_diaz:,.0f}  |  Sin vendedor: ${total_sin:,.0f}")
        y -= 50
        def _header(yy):
            p.setFillColorRGB(1, 0.84, 0)
            p.rect(40, yy-6, w-80, 22, fill=1, stroke=0)
            p.setFillColorRGB(0, 0, 0)
            p.setFont("Helvetica-Bold", 8)
            p.drawString(45, yy+2, "CODIGO")
            p.drawString(110, yy+2, "CLIENTE")
            p.drawString(255, yy+2, "FECHA")
            p.drawString(320, yy+2, "VENDEDOR")
            p.drawString(410, yy+2, "PAGO")
            p.drawRightString(560, yy+2, "TOTAL")
            return yy - 25
        y = _header(y)
        if count == 0:
            p.setFillColorRGB(0.4, 0.4, 0.4)
            p.setFont("Helvetica", 10)
            p.drawCentredString(w/2, y, "No hubo ventas en este mes.")
            y -= 20
        for idx, v in enumerate(ventas):
            if y < 120:
                p.showPage()
                y = h-50
                y = _header(y)
            if idx % 2 == 0:
                p.setFillColorRGB(0.96, 0.96, 0.96)
                p.rect(40, y-4, w-80, 16, fill=1, stroke=0)
            p.setFillColorRGB(0, 0, 0)
            p.setFont("Helvetica", 8.5)
            vend = "Halcon" if _vend(v) == 'HALCON' else ("Diaz" if _vend(v) == 'DIAZ' else "-")
            try:
                cliente_nombre = v.cliente.nombre if getattr(v, 'cliente', None) else ""
            except Exception:
                cliente_nombre = ""
            try:
                fecha_txt = v.fecha_venta.strftime('%d/%m %H:%M') if getattr(v, 'fecha_venta', None) else ""
            except Exception:
                fecha_txt = ""
            p.drawString(45, y, str(getattr(v, 'codigo', ''))[:12])
            p.drawString(110, y, str(cliente_nombre)[:26])
            p.drawString(255, y, fecha_txt)
            p.drawString(320, y, vend)
            p.drawString(410, y, str(getattr(v, 'forma_pago', ''))[:10])
            p.drawRightString(560, y, f"${_tot(v):,.0f}")
            y -= 16
        y -= 12
        p.setStrokeColorRGB(0.8, 0.8, 0.8)
        p.line(340, y, w-40, y)
        y -= 18
        p.setFont("Helvetica-Bold", 11)
        p.setFillColorRGB(0, 0, 0)
        p.drawRightString(460, y, "TOTAL MES:")
        p.drawRightString(560, y, f"${total_mes:,.0f}")
        y -= 30
        p.setFont("Helvetica", 8.5)
        p.setFillColorRGB(0.3, 0.3, 0.3)
        p.drawString(40, y, f"Alias: {d.get('alias', '')} | {d.get('direccion', '')}")
        p.setFont("Helvetica-Bold", 8)
        p.setFillColorRGB(0.5, 0.5, 0.5)
        p.drawCentredString(w/2, 40, "Gracias por confiar en HALCON EQUIPAMIENTOS!")
        p.showPage()
        p.save()
        return response
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)

@login_required
def fiados_view(request):
    filtro = request.GET.get('filtro', 'pendientes')
    cuentas = CuentaFiado.objects.select_related('cliente', 'venta').prefetch_related('pagos').order_by('-creada')
    if filtro == 'pendientes':
        cuentas = cuentas.filter(cancelada=False)
    elif filtro == 'canceladas':
        cuentas = cuentas.filter(cancelada=True)
    total_deuda = cuentas.filter(cancelada=False).aggregate(Sum('saldo'))['saldo__sum'] or 0
    total_cobrado = CuentaFiado.objects.aggregate(Sum('pagado'))['pagado__sum'] or 0
    total_fiado = CuentaFiado.objects.aggregate(Sum('monto_total'))['monto_total__sum'] or 0
    clientes = Cliente.objects.all().order_by('nombre')[:200]
    return render(request, 'fiados.html', {
        'cuentas': cuentas,
        'total_deuda': total_deuda,
        'total_cobrado': total_cobrado,
        'total_fiado': total_fiado,
        'clientes': clientes,
        'filtro': filtro,
        'datos': DATOS_EMPRESA,
    })

@login_required
@csrf_exempt
def api_fiado_pago(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        cuenta_id = d.get('cuenta_id') or d.get('id')
        try:
            monto = float(str(d.get('monto', 0)).replace(',', '.'))
        except:
            monto = 0
        forma_pago = str(d.get('forma_pago', 'EFECTIVO') or 'EFECTIVO').strip().upper()
        nota = str(d.get('nota', '') or '').strip()
        if not cuenta_id:
            return JsonResponse({'ok': False, 'error': 'Falta cuenta_id'})
        if monto <= 0:
            return JsonResponse({'ok': False, 'error': 'El monto debe ser mayor a 0'})
        cuenta = CuentaFiado.objects.select_related('cliente', 'venta').get(id=cuenta_id)
        if cuenta.cancelada:
            return JsonResponse({'ok': False, 'error': 'Esta cuenta ya esta cancelada'})
        if monto > float(cuenta.saldo):
            return JsonResponse({'ok': False, 'error': f'El monto (${monto:,.0f}) supera lo que debe (${float(cuenta.saldo):,.0f})'})
        with transaction.atomic():
            mov = MovimientoCaja.objects.create(
                tipo='INGRESO',
                concepto=f"Pago fiado - {cuenta.cliente.nombre}" + (f" - {cuenta.venta.codigo}" if cuenta.venta else " - Deuda vieja"),
                monto=monto,
                forma_pago=forma_pago,
                venta=cuenta.venta,
                nota=nota,
            )
            PagoFiado.objects.create(cuenta=cuenta, monto=monto, forma_pago=forma_pago, movimiento_caja=mov, nota=nota)
            cuenta.pagado = float(cuenta.pagado or 0) + monto
            cuenta.saldo = float(cuenta.saldo or 0) - monto
            if float(cuenta.saldo) <= 0:
                cuenta.saldo = 0
                cuenta.cancelada = True
            cuenta.save()
            _log_accion(request, f"Pago fiado {cuenta.cliente.nombre} ${monto:,.0f} {forma_pago} - queda debiendo ${float(cuenta.saldo):,.0f}")
        return JsonResponse({'ok': True, 'nuevo_saldo': float(cuenta.saldo), 'pagado': float(cuenta.pagado), 'cancelada': cuenta.cancelada})
    except CuentaFiado.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Cuenta no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_fiado_saldo_inicial(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        cliente_nombre = str(d.get('cliente_nombre', '') or '').strip()
        try:
            monto = float(str(d.get('monto', 0)).replace(',', '.'))
        except:
            monto = 0
        nota = str(d.get('nota', '') or '').strip() or 'Del cuaderno'
        telefono = str(d.get('telefono', '') or '').strip()
        if not cliente_nombre:
            return JsonResponse({'ok': False, 'error': 'Falta cliente'})
        if monto <= 0:
            return JsonResponse({'ok': False, 'error': 'El monto debe ser mayor a 0'})
        cliente, _ = Cliente.objects.get_or_create(nombre=cliente_nombre, defaults={'telefono': telefono})
        if telefono:
            cliente.telefono = telefono
            cliente.save()
        cuenta = CuentaFiado.objects.create(
            cliente=cliente, venta=None, origen='SALDO_INICIAL',
            monto_total=monto, saldo=monto, pagado=0, nota=nota,
        )
        _log_accion(request, f"Cargo deuda vieja fiado {cliente.nombre} ${monto:,.0f} - {nota} - SIN venta, SIN caja")
        return JsonResponse({'ok': True, 'cuenta_id': cuenta.id, 'cliente': cliente.nombre, 'saldo': float(cuenta.saldo)})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
def api_fiado_detalle(request, cuenta_id):
    try:
        cuenta = CuentaFiado.objects.select_related('cliente', 'venta').prefetch_related('pagos__movimiento_caja').get(id=cuenta_id)
        pagos = [{
            'id': p.id,
            'monto': float(p.monto),
            'forma_pago': p.forma_pago,
            'fecha': p.fecha.strftime('%d/%m/%Y %H:%M'),
            'nota': p.nota or '',
        } for p in cuenta.pagos.order_by('-fecha')]
        venta_codigo = cuenta.venta.codigo if cuenta.venta else None
        return JsonResponse({
            'ok': True,
            'cuenta_id': cuenta.id,
            'cliente': cuenta.cliente.nombre,
            'telefono': cuenta.cliente.telefono or '',
            'venta': venta_codigo,
            'origen': cuenta.get_origen_display(),
            'monto_total': float(cuenta.monto_total),
            'pagado': float(cuenta.pagado),
            'saldo': float(cuenta.saldo),
            'cancelada': cuenta.cancelada,
            'nota': cuenta.nota or '',
            'creada': cuenta.creada.strftime('%d/%m/%Y %H:%M'),
            'pagos': pagos,
        })
    except CuentaFiado.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Cuenta no existe'})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_fiado_eliminar(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        cuenta_id = d.get('cuenta_id') or d.get('id')
        if not cuenta_id:
            return JsonResponse({'ok': False, 'error': 'Falta cuenta_id'})
        try:
            cuenta = CuentaFiado.objects.select_related('cliente', 'venta').get(id=cuenta_id)
        except CuentaFiado.DoesNotExist:
            return JsonResponse({'ok': False, 'error': 'Cuenta no existe'})
        if cuenta.venta is not None:
            return JsonResponse({'ok': False, 'error': f"Esta cuenta es de la venta {cuenta.venta.codigo}. Borra la venta desde Ventas para borrar todo junto."})
        with transaction.atomic():
            pagos = list(PagoFiado.objects.select_related('movimiento_caja').filter(cuenta=cuenta))
            caja_borrada = 0
            total_pagos_borrados = 0
            for pago in pagos:
                total_pagos_borrados += float(pago.monto or 0)
                mov = getattr(pago, 'movimiento_caja', None)
                if mov:
                    caja_borrada += 1
                    mov.delete()
                pago.delete()
            cliente_nombre = cuenta.cliente.nombre
            monto_total = float(cuenta.monto_total or 0)
            cuenta.delete()
            _log_accion(request, f"Elimino deuda vieja fiado {cliente_nombre} total {monto_total} pagos borrados {len(pagos)} (${total_pagos_borrados:,.0f}) caja borrada {caja_borrada}")
        return JsonResponse({
            'ok': True,
            'cliente': cliente_nombre,
            'total': monto_total,
            'pagos_borrados': len(pagos),
            'caja_descontada': total_pagos_borrados,
            'mensaje': f"Deuda vieja de {cliente_nombre} eliminada. Caja descontada: ${total_pagos_borrados:,.0f}."
        })
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
@csrf_exempt
def api_fiado_eliminar(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Metodo no permitido'})
    try:
        d = json.loads(request.body)
        cuenta_id = d.get('cuenta_id') or d.get('id')
        if not cuenta_id:
            return JsonResponse({'ok': False, 'error': 'Falta cuenta_id'})
        try:
            cuenta = CuentaFiado.objects.select_related('cliente', 'venta').get(id=cuenta_id)
        except CuentaFiado.DoesNotExist:
            return JsonResponse({'ok': False, 'error': 'Cuenta no existe'})
        if cuenta.venta is not None:
            return JsonResponse({'ok': False, 'error': f"Esta cuenta es de la venta {cuenta.venta.codigo}. Borra la venta desde Ventas para borrar todo junto."})
        with transaction.atomic():
            pagos = list(PagoFiado.objects.select_related('movimiento_caja').filter(cuenta=cuenta))
            caja_borrada = 0
            total_pagos_borrados = 0
            for pago in pagos:
                total_pagos_borrados += float(pago.monto or 0)
                mov = getattr(pago, 'movimiento_caja', None)
                if mov:
                    caja_borrada += 1
                    mov.delete()
                pago.delete()
            cliente_nombre = cuenta.cliente.nombre
            monto_total = float(cuenta.monto_total or 0)
            cuenta.delete()
            _log_accion(request, f"Elimino deuda vieja fiado {cliente_nombre} total {monto_total} pagos borrados {len(pagos)} (${total_pagos_borrados:,.0f}) caja borrada {caja_borrada}")
        return JsonResponse({
            'ok': True,
            'cliente': cliente_nombre,
            'total': monto_total,
            'pagos_borrados': len(pagos),
            'caja_descontada': total_pagos_borrados,
            'mensaje': f"Deuda vieja de {cliente_nombre} eliminada. Caja descontada: ${total_pagos_borrados:,.0f}."
        })
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

@login_required
def pdf_venta(request, codigo):
    try:
        venta = Venta.objects.select_related('cliente').prefetch_related('items__producto').get(codigo=str(codigo).strip().upper())
    except Venta.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Venta no encontrada'}, status=404)
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{venta.codigo}.pdf"'
    p = canvas.Canvas(response, pagesize=A4)
    w, h = A4
    d = DATOS_EMPRESA
    p.setFillColorRGB(0.08,0.08,0.08)
    p.rect(0, h-120, w, 120, fill=1, stroke=0)
    try:
        logo_path = os.path.join(settings.BASE_DIR, 'equipamientos', 'static', 'logo_halcon_circular.png')
        if os.path.exists(logo_path):
            p.drawImage(ImageReader(logo_path), 35, h-95, width=65, height=65, mask='auto')
    except: pass
    p.setFillColorRGB(1,1,1)
    p.setFont("Helvetica-Bold", 16)
    p.drawString(115, h-38, "HALCÓN EQUIPAMIENTOS")
    p.setFont("Helvetica", 9)
    p.setFillColorRGB(0.9,0.9,0.9)
    p.drawString(115, h-52, f"{d['direccion']}")
    p.drawString(115, h-64, f"WhatsApp: {d['whatsapp']}")
    p.drawString(115, h-76, f"Instagram: @{d['instagram']}")
    p.setFillColorRGB(1,0.84,0)
    p.setFont("Helvetica-Bold", 11)
    p.drawRightString(w-35, h-40, "COMPROBANTE DE VENTA")
    p.setFillColorRGB(1,1,1)
    p.setFont("Helvetica-Bold", 15)
    p.drawRightString(w-35, h-56, f"{venta.codigo}")
    p.setFont("Helvetica", 9)
    p.setFillColorRGB(0.8,0.8,0.8)
    fecha_txt = venta.fecha_venta.strftime('%d/%m/%Y %H:%M') if getattr(venta, 'fecha_venta', None) else ''
    p.drawRightString(w-35, h-70, fecha_txt)
    p.setFillColorRGB(0.13,0.13,0.13)
    p.roundRect(40, h-185, w-80, 55, 10, fill=1, stroke=0)
    p.setFillColorRGB(1,0.55,0)
    p.rect(40, h-185, 4, 55, fill=1, stroke=0)
    p.setFillColorRGB(1,1,1)
    p.setFont("Helvetica-Bold", 11)
    cliente_nombre = venta.cliente.nombre if venta.cliente else ''
    cliente_tel = (venta.cliente.telefono or '') if venta.cliente else ''
    p.drawString(60, h-160, f"CLIENTE: {cliente_nombre.upper()}")
    p.setFont("Helvetica", 9.5)
    p.drawString(60, h-175, f"Tel: {cliente_tel} | Vehículo: {venta.vehiculo or ''}")
    y = h-225
    p.setFillColorRGB(1,0.84,0)
    p.rect(40, y-6, w-80, 22, fill=1, stroke=0)
    p.setFillColorRGB(0,0,0)
    p.setFont("Helvetica-Bold", 9)
    p.drawString(45, y+2, "CODIGO")
    p.drawString(120, y+2, "PRODUCTO")
    p.drawString(380, y+2, "CANT")
    p.drawString(420, y+2, "P.UNIT")
    p.drawString(490, y+2, "SUBTOTAL")
    y -= 25
    subtotal_items = 0
    for idx, it in enumerate(venta.items.all()):
        if y < 170:
            p.showPage()
            y = h-50
        if idx % 2 == 0:
            p.setFillColorRGB(0.96,0.96,0.96)
            p.rect(40, y-4, w-80, 16, fill=1, stroke=0)
        p.setFillColorRGB(0,0,0)
        p.setFont("Helvetica", 9)
        if getattr(it, 'es_manual', False) or not it.producto:
            codigo_item = "MANUAL"
            nombre = (it.nombre_manual or 'MANUAL')[:52]
        else:
            codigo_item = it.producto.codigo[:14]
            nombre = it.producto.nombre[:52]
        precio_u = float(it.precio or 0)
        cantidad = int(it.cantidad or 1)
        subtotal_items += precio_u * cantidad
        p.drawString(45, y, codigo_item)
        p.drawString(120, y, nombre)
        p.drawCentredString(390, y, str(cantidad))
        p.drawRightString(460, y, f"${precio_u:,.0f}")
        p.drawRightString(560, y, f"${precio_u * cantidad:,.0f}")
        y -= 16
    colocacion = float(venta.colocacion or 0)
    descuento_monto = float(getattr(venta, 'descuento_monto', 0) or 0)
    descuento_pct = float(getattr(venta, 'descuento_porcentaje', 0) or 0)
    subtotal = float(getattr(venta, 'subtotal_productos', 0) or 0)
    if subtotal <= 0:
        subtotal = subtotal_items
    y -= 12
    p.setStrokeColorRGB(0.8,0.8,0.8)
    p.line(340, y, w-40, y)
    y -= 18
    p.setFont("Helvetica", 10)
    p.setFillColorRGB(0,0,0)
    p.drawRightString(460, y, "Subtotal productos:")
    p.drawRightString(560, y, f"${subtotal:,.0f}")
    if descuento_monto > 0:
        y -= 16
        p.setFillColorRGB(0.8,0,0)
        p.drawRightString(460, y, f"Descuento {descuento_pct:g}%:")
        p.drawRightString(560, y, f"-${descuento_monto:,.0f}")
        p.setFillColorRGB(0,0,0)
    if colocacion > 0:
        y -= 16
        p.drawRightString(460, y, "Mano de obra / Instalación:")
        p.drawRightString(560, y, f"${colocacion:,.0f}")
    y -= 26
    p.setFillColorRGB(1,0.84,0)
    p.roundRect(360, y-8, 200, 30, 8, fill=1, stroke=0)
    p.setFillColorRGB(0,0,0)
    p.setFont("Helvetica-Bold", 12)
    p.drawRightString(550, y, f"TOTAL: ${float(venta.total or 0):,.0f}")
    y -= 45
    formas = {
        'EFECTIVO': 'Efectivo',
        'TRANSFERENCIA': 'Transferencia',
        'TARJETA': 'Tarjeta',
        'CHEQUE': 'Cheque',
        'ECHEQ': 'EcheQ',
        'CUENTA_CORRIENTE': 'Cta. Cte.',
    }
    forma_txt = formas.get(str(venta.forma_pago or '').strip().upper(), str(venta.forma_pago or ''))
    vendedor_txt = 'Electromecánica Díaz' if getattr(venta, 'vendedor', '') == 'DIAZ' else 'Halcón Equipamientos'
    p.setFillColorRGB(0.08,0.08,0.08)
    p.setFont("Helvetica-Bold", 9.5)
    p.drawString(40, y, f"Forma de pago: {forma_txt}")
    y -= 15
    p.drawString(40, y, f"Vendedor: {vendedor_txt}")
    y -= 15
    p.setFont("Helvetica", 8.5)
    p.setFillColorRGB(0.3,0.3,0.3)
    p.drawString(40, y, f"Alias: {d['alias']} | {d['direccion']}")
    p.setFont("Helvetica-Bold", 8)
    p.setFillColorRGB(0.5,0.5,0.5)
    p.drawCentredString(w/2, 40, d['footer'])
    p.showPage()
    p.save()
    return response