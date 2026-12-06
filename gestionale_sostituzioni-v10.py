import streamlit as st
import pandas as pd
import csv
import re
import os

# Configurazione della pagina Streamlit
st.set_page_config(
    page_title="Gestione Sostituzioni Scolastiche",
    page_icon="🏫",
    layout="wide"
)

# Gestione Authentication con Password
if 'authenticated' not in st.session_state:
    st.session_state.authenticated = False

def check_password():
    if st.session_state.get('password_input') == 'sostituzioni':
        st.session_state.authenticated = True
        if 'password_error' in st.session_state:
            del st.session_state['password_error']
    else:
        st.session_state.password_error = "Password errata! Riprova."

if not st.session_state.authenticated:
    st.markdown("<h1 style='text-align: center;'>🏫 Gestione Sostituzioni Scolastiche</h1>", unsafe_allow_html=True)
    st.markdown("<h3 style='text-align: center; color: #555;'>Accesso Riservato al Personale Scolastico</h3>", unsafe_allow_html=True)
    st.write("")
    
    col_l1, col_l2, col_l3 = st.columns([1, 2, 1])
    with col_l2:
        st.info("🔒 Inserisci la password dell'istituto per accedere al gestionale.")
        st.text_input("Password di Accesso:", type="password", key="password_input", on_change=check_password)
        st.button("🔑 Accedi", on_click=check_password)
        if st.session_state.get('password_error'):
            st.error(st.session_state.password_error)
    st.stop()

# BARRA LATERALE PER LOGOUT
with st.sidebar:
    st.markdown("### 👤 Sessione Attiva")
    if st.button("🔒 Esci (Logout)"):
        st.session_state.authenticated = False
        st.rerun()
    st.markdown("---")

st.title("🏫 Gestione Sostituzioni Scolastiche - Web App (v10)")
st.markdown("Applicazione automatica per la ricerca e l'assegnazione delle supplenze basata sulle regole dell'istituto e sugli orari aggiornati.")

# Parsing del file Orario Docenti Completo / Ultimo (Curricolari)
@st.cache_data
def parse_completo_content(file_content_str):
    lines = [l.strip() for l in file_content_str.split('\n') if l.strip()]
    rows = [list(csv.reader([line], delimiter=';'))[0] for line in lines]
    days = ['Lunedì', 'Martedì', 'Mercoledì', 'Giovedì', 'Venerdì']
    teachers = {}
    
    # Identifica da quale riga iniziano i docenti (dopo gli header)
    start_row = 3
    for idx, r in enumerate(rows[:5]):
        if r and len(r) > 0 and r[0].strip().lower() in ['docente', 'professori']:
            start_row = idx + 1
            break
            
    for r in rows[start_row:]:
        if not r or not any(r): continue
        prof = r[0].strip()
        if prof == '' or prof.lower().startswith('docente') or prof.lower().startswith('professori'): 
            continue
        teacher_name = prof.upper()
        if len(r) < 32: continue
        
        teacher_sched = {d: {h: '' for h in range(1, 7)} for d in days}
        for d_idx, day in enumerate(days):
            start_col = 2 + d_idx * 6
            for h in range(1, 7):
                c_val = r[start_col + h - 1].strip() if start_col + h - 1 < len(r) else ''
                teacher_sched[day][h] = c_val
                
        if teacher_name not in teachers:
            teachers[teacher_name] = teacher_sched
        else:
            for d in days:
                for h in range(1, 7):
                    if not teachers[teacher_name][d][h] and teacher_sched[d][h]:
                        teachers[teacher_name][d][h] = teacher_sched[d][h]
    return teachers

# Parsing del file Orario Docenti Sostegno
@st.cache_data
def parse_sostegno_content(file_content_str):
    lines = [l.strip() for l in file_content_str.split('\n') if l.strip()]
    rows = [list(csv.reader([line], delimiter=';'))[0] for line in lines]
    days = ['Lunedì', 'Martedì', 'Mercoledì', 'Giovedì', 'Venerdì']
    teachers = {}
    
    start_row = 4
    for idx, r in enumerate(rows[:6]):
        if r and len(r) > 1 and r[1].strip().lower() in ['professori', 'docenti']:
            start_row = idx + 1
            break
            
    for r in rows[start_row:]:
        if not r or not any(r): continue
        cls = r[0].strip() if len(r) > 0 else ''
        prof = r[1].strip() if len(r) > 1 else ''
        if not prof or prof.lower().startswith('professori') or prof.lower().startswith('classi'): continue
        
        teacher_name = prof.upper()
        if len(r) < 32: continue
        
        teacher_sched = {d: {h: '' for h in range(1, 7)} for d in days}
        assigned_classes = [c.strip().upper() for c in cls.split('/') if c.strip()]
        
        for d_idx, day in enumerate(days):
            start_col = 2 + d_idx * 6
            for h in range(1, 7):
                c_val = r[start_col + h - 1].strip() if start_col + h - 1 < len(r) else ''
                teacher_sched[day][h] = c_val
                
        teachers[teacher_name] = {
            'schedule': teacher_sched,
            'assigned_classes': assigned_classes
        }
    return teachers

def get_first_last_scheduled_hour(teacher_schedule_day):
    hours_with_activity = []
    for h in range(1, 7):
        val = teacher_schedule_day.get(h, '').strip().lower()
        if val and val not in ['-', 'x', 'r']:
            hours_with_activity.append(h)
    if not hours_with_activity:
        return None, None, 0
    return min(hours_with_activity), max(hours_with_activity), len(hours_with_activity)

# Inizializzazione registro supplenze in sessione
if 'assignments' not in st.session_state:
    st.session_state.assignments = []

def find_curricular_substitutes(sched_completo, absent_teacher, day, hour, target_class, existing_assignments):
    candidates = []
    
    for tname, t_days in sched_completo.items():
        if tname == absent_teacher:
            continue
        
        cell_val = t_days[day][hour].strip()
        cell_val_lower = cell_val.lower()
        
        # 1. Esclusione se presente 'x' o 'r' (giorno libero / ricevimento)
        if cell_val_lower in ['x', 'r']:
            continue
        
        # 2. Regola speciale per TERESA e SCARNERA (possono fare supplenza SOLO su 'p')
        if any(k in tname for k in ['TERESA', 'SCARNERA']):
            if cell_val_lower != 'p':
                continue
        
        # 3. REGOLA MULTI-ASSENZE: Un docente non può fare supplenza contemporaneamente in 2 classi diverse nella stessa ora
        already_assigned_same_hour = any(
            (a.get('Docente Sostituto Base') == tname or a.get('Docente Sostituto') == tname)
            and a['Giorno'] == day 
            and a['Ora'] == f"{hour}ª Ora" 
            for a in existing_assignments
        )
        if already_assigned_same_hour:
            continue

        # 4. Limite massimo 5 ore giornaliere totali (RIGIDO: NESSUN DOCENTE PUÒ FARE 6 ORE TOTALI!)
        first_h, last_h, count_h = get_first_last_scheduled_hour(t_days[day])
        extra_assigned_today = sum(1 for a in existing_assignments if (a.get('Docente Sostituto Base') == tname or a.get('Docente Sostituto') == tname) and a['Giorno'] == day)
        total_hours_today = count_h + extra_assigned_today
        
        if total_hours_today >= 5:
            continue
            
        # 5. Limite massimo 2 ore di supplenza nella stessa classe allo stesso docente
        subs_in_this_class = sum(1 for a in existing_assignments if (a.get('Docente Sostituto Base') == tname or a.get('Docente Sostituto') == tname) and a['Classe'] == target_class)
        if subs_in_this_class >= 2:
            continue
            
        # 6. Esclusione se già impegnato in lezione di classe
        is_teaching_class = bool(cell_val and cell_val_lower not in ['d', 'p', 'x', 'r', '-'])
        if is_teaching_class:
            continue
            
        priority = None
        sub_type = None
        
        # PRIORITÀ 1: Ore di Potenziamento (P) - Prima P!
        if cell_val_lower == 'p':
            priority = 1
            sub_type = "Ora di P (Potenziamento)"
        # PRIORITÀ 2: Ore di Disposizione (D) - Poi D!
        elif cell_val_lower == 'd':
            priority = 2
            sub_type = "Ora di D (Disposizione)"
        # PRIORITÀ 3: Ore Buche
        elif cell_val == '' or cell_val == '-':
            # Vincolo ora di ingresso: se entra alla 2ª ora o dopo, non può fare supplenza prima del suo inizio lezione
            if first_h is None or hour < first_h:
                continue
            priority = 3
            sub_type = "Ora Buca (Ora Eccedente / Straordinaria)"
            
        if priority is not None:
            candidates.append({
                'Docente': tname,
                'Priorità': f"Priorità {priority}",
                'Tipo Copertura': sub_type,
                'Stato in Orario': cell_val if cell_val else 'Buca',
                'Supplenze Totali Oggi': extra_assigned_today,
                'Ore Lezione Oggi': count_h,
                'Fascia Presenza': f"{first_h}ª - {last_h}ª ora" if first_h else "Nessuna lezione",
                '_priority_num': priority,
                '_extra_today': extra_assigned_today
            })
            
    # Ordinamento: 1) Priorità (1: P, 2: D, 3: Buca), 2) Meno supplenze oggi, 3) Meno ore lezione oggi, 4) Nome
    candidates.sort(key=lambda x: (x['_priority_num'], x['_extra_today'], x['Ore Lezione Oggi'], x['Docente']))
    return candidates

def find_sostegno_in_class(sched_sostegno, day, hour, target_class, existing_assignments):
    sostegno_found = []
    target_clean = target_class.strip().upper()
    if not target_clean:
        return sostegno_found
        
    for s_name, s_info in sched_sostegno.items():
        cell_val = s_info['schedule'][day][hour].strip().upper()
        if target_clean in cell_val or cell_val in target_clean or any(target_clean == c for c in s_info['assigned_classes']):
            if cell_val not in ['D', 'P', 'X', 'R', '-', '']:
                already_busy = any(
                    (a.get('Docente Sostituto Base') == s_name or a.get('Docente Sostituto') == s_name)
                    and a['Giorno'] == day 
                    and a['Ora'] == f"{hour}ª Ora" 
                    for a in existing_assignments
                )
                if not already_busy:
                    sostegno_found.append({
                        'Docente': s_name,
                        'Classe Assegnata': cell_val,
                        'Tipo': 'Docente di Sostegno in Classe (Co-presenza)'
                    })
    return sostegno_found

# Caricamento automatico con supporto per file locali e upload manuale
st.sidebar.header("📁 Orari Scolastici")

# Ricerca automatica dei file CSV nelle cartelle locali
default_completo_paths = [
    '/workspace/knowledge/orario_docenti_ultimo.csv',
    '/workspace/knowledge/Orario_Docenti_Completo.csv',
    'orario_docenti_ultimo.csv',
    'Orario_Docenti_Completo.csv'
]
default_sostegno_paths = [
    '/workspace/knowledge/orario_docenti_sostegno.csv',
    'orario_docenti_sostegno.csv'
]

file_completo = st.sidebar.file_uploader("Opzionale: Carica CSV Orario Docenti Curricolari", type=['csv'], key="upload_completo")
file_sostegno = st.sidebar.file_uploader("Opzionale: Carica CSV Orario Docenti Sostegno", type=['csv'], key="upload_sostegno")

schedule_completo = None
schedule_sostegno = None

if file_completo is not None:
    schedule_completo = parse_completo_content(file_completo.getvalue().decode('utf-8-sig', errors='ignore'))
    st.sidebar.success("CSV Curricolari caricato da upload!")
else:
    for p in default_completo_paths:
        if os.path.exists(p):
            try:
                with open(p, 'r', encoding='utf-8-sig', errors='ignore') as f:
                    schedule_completo = parse_completo_content(f.read())
                st.sidebar.info(f"Caricato file: {os.path.basename(p)}")
                break
            except Exception:
                pass

if file_sostegno is not None:
    schedule_sostegno = parse_sostegno_content(file_sostegno.getvalue().decode('utf-8-sig', errors='ignore'))
    st.sidebar.success("CSV Sostegno caricato da upload!")
else:
    for p in default_sostegno_paths:
        if os.path.exists(p):
            try:
                with open(p, 'r', encoding='utf-8-sig', errors='ignore') as f:
                    schedule_sostegno = parse_sostegno_content(f.read())
                st.sidebar.info(f"Caricato file: {os.path.basename(p)}")
                break
            except Exception:
                pass

if not schedule_completo or not schedule_sostegno:
    st.warning("⚠️ Carica i file CSV degli orari nella barra laterale per procedere.")
else:
    teachers_list = sorted(list(schedule_completo.keys()))
    sostegno_list = sorted(list(schedule_sostegno.keys()))
    days_list = ['Lunedì', 'Martedì', 'Mercoledì', 'Giovedì', 'Venerdì']
    hours_list = [1, 2, 3, 4, 5, 6]

    st.subheader("🔍 Generazione Automatica Sostituzioni per Docente Assente")

    col1, col2 = st.columns(2)
    with col1:
        absent_teacher = st.selectbox("Seleziona Docente Assente", teachers_list)
    with col2:
        selected_day = st.selectbox("Seleziona Giorno Assenza", days_list)

    # Estrazione automatica delle ore di lezione del docente assente
    absent_day_sched = schedule_completo[absent_teacher][selected_day]
    hours_to_cover = []
    for h in hours_list:
        c_val = absent_day_sched.get(h, '').strip()
        if c_val and c_val.lower() not in ['-', 'x', 'r', 'd', 'p']:
            hours_to_cover.append((h, c_val))

    st.markdown(f"### 📋 Ore di Lezione da Coprire per **{absent_teacher}** ({selected_day})")

    if not hours_to_cover:
        st.info(f"Il docente **{absent_teacher}** non ha ore di lezione da coprire il giorno **{selected_day}**.")
    else:
        for hour, target_class in hours_to_cover:
            st.markdown(f"#### ⏰ {hour}ª Ora — Classe **{target_class}**")
            
            # Ricerca docenti curricolari in P, D, Ora Buca
            candidates_curr = find_curricular_substitutes(
                schedule_completo, absent_teacher, selected_day, hour, target_class, st.session_state.assignments
            )
            
            # Ricerca docenti di sostegno già presenti in quella classe (co-presenza)
            candidates_sost = find_sostegno_in_class(
                schedule_sostegno, selected_day, hour, target_class, st.session_state.assignments
            )

            # REGOLA PRINCIPALE:
            # 1. Se c'è almeno un docente curricolare disponibile (P, D, Ora Buca), si usa il docente curricolare.
            # 2. Se NON c'è nessun docente curricolare disponibile, si usa il docente di sostegno della classe!
            if candidates_curr:
                st.markdown("**Docenti Curricolari Disponibili (Ordinati per Priorità: 1° P, 2° D, 3° Buca):**")
                df_c = pd.DataFrame(candidates_curr).drop(columns=['_priority_num', '_extra_today'])
                st.dataframe(df_c, use_container_width=True)
                
                if candidates_sost:
                    st.info(f"💡 *In classe {target_class} è presente anche il Docente di Sostegno:* **{', '.join([s['Docente'] for s in candidates_sost])}** (Co-presenza)")
            else:
                st.warning("⚠️ Nessun docente curricolare in P, D o Ora Buca è disponibile in quest'ora.")
                if candidates_sost:
                    st.success(f"🟢 **Soluzione Consigliata (Docente in Classe):** Utilizzare il Docente di Sostegno già presente in **{target_class}**: **{', '.join([s['Docente'] for s in candidates_sost])}**.")
                else:
                    st.info("Nessun docente di sostegno presente in classe per quest'ora. Procedere con la selezione manuale.")

            # Modulo di Assegnazione per l'ora corrente
            col_sel1, col_sel2, col_sel3 = st.columns([2, 2, 1])
            
            suggested_options = []
            options_map = {}

            # Opzioni Curricolari
            for c in candidates_curr:
                label = f"⭐ [{c['Priorità']}] {c['Docente']} ({c['Tipo Copertura']})"
                suggested_options.append(label)
                options_map[label] = (c['Docente'], c['Tipo Copertura'], c['Docente'])

            # Opzioni Sostegno in classe
            for s in candidates_sost:
                label = f"🤝 [SOSTEGNO IN CLASSE] {s['Docente']} (Co-presenza in {target_class})"
                suggested_options.append(label)
                options_map[label] = (s['Docente'], "Docente di Sostegno in Classe (Co-presenza)", s['Docente'])

            all_manual_options = ["SOSTEGNO (Scrittura a mano)"] + teachers_list + sostegno_list

            with col_sel1:
                assign_mode = st.radio(
                    "Modalità Selezione", 
                    ["Da Suggeriti / Consigliati", "Assegnazione Manuale Libera"],
                    key=f"mode_{selected_day}_{hour}"
                )

            with col_sel2:
                if assign_mode == "Da Suggeriti / Consigliati" and suggested_options:
                    chosen_option = st.selectbox("Seleziona Sostituto Consigliato", suggested_options, key=f"select_sug_{selected_day}_{hour}")
                    chosen_sub_name, chosen_type, base_name = options_map[chosen_option]
                    sostegno_custom_input = ""
                else:
                    chosen_manual = st.selectbox("Seleziona Docente Manualmente", all_manual_options, key=f"select_man_{selected_day}_{hour}")
                    if chosen_manual == "SOSTEGNO (Scrittura a mano)":
                        sostegno_custom_input = st.text_input("Inserisci Nome Docente di Sostegno:", placeholder="Es. Rossi Mario", key=f"custom_sost_{selected_day}_{hour}")
                        chosen_sub_name = f"SOSTEGNO ({sostegno_custom_input.strip()})" if sostegno_custom_input.strip() else "SOSTEGNO"
                        chosen_type = "Assegnazione Manuale Sostegno"
                        base_name = "SOSTEGNO"
                    else:
                        chosen_sub_name = chosen_manual
                        base_name = chosen_manual
                        sostegno_custom_input = ""
                        chosen_type = "Assegnazione Manuale (Ora Eccedente / Straordinaria)"

            with col_sel3:
                st.write("")
                st.write("")
                if st.button("➕ Assegna", key=f"btn_assign_{selected_day}_{hour}"):
                    already_busy = any(
                        (a.get('Docente Sostituto Base') == base_name or a.get('Docente Sostituto') == chosen_sub_name)
                        and a['Giorno'] == selected_day 
                        and a['Ora'] == f"{hour}ª Ora" 
                        for a in st.session_state.assignments
                    )
                    if already_busy:
                        st.error(f"⚠️ {chosen_sub_name} ha già una supplenza nella stessa ora ({hour}ª Ora) in un'altra classe!")
                    else:
                        is_extra = "SÌ" if ("Ora Buca" in chosen_type or "Straordinaria" in chosen_type) else "NO"
                        new_sub = {
                            "Giorno": selected_day,
                            "Ora": f"{hour}ª Ora",
                            "Docente Assente": absent_teacher,
                            "Classe": target_class,
                            "Docente Sostituto": chosen_sub_name,
                            "Docente Sostituto Base": base_name,
                            "Tipo Copertura": chosen_type,
                            "Ora Eccedente (Pagamento/Recupero)": is_extra
                        }
                        st.session_state.assignments.append(new_sub)
                        st.success(f"Assegnata a {chosen_sub_name}!")
                        st.rerun()

            st.markdown("---")

    st.subheader("📑 Registro Supplenze Assegnate e Report Straordinari")

    if st.session_state.assignments:
        df_assignments = pd.DataFrame(st.session_state.assignments).drop(columns=['Docente Sostituto Base'], errors='ignore')
        st.dataframe(df_assignments, use_container_width=True)

        df_eccedenti = df_assignments[df_assignments["Ora Eccedente (Pagamento/Recupero)"] == "SÌ"]
        
        st.markdown("#### 💰 Report Ore Eccedenti / Straordinarie (Docenti in Ora Buca / Fuori D/P)")
        if not df_eccedenti.empty:
            summary_eccedenti = df_eccedenti.groupby("Docente Sostituto").size().reset_index(name="Totale Ore Eccedenti")
            st.dataframe(summary_eccedenti, use_container_width=True)
        else:
            st.info("Nessuna ora eccedente straordinaria accumulata finora.")

        col_act1, col_act2 = st.columns(2)
        with col_act1:
            csv_report = df_assignments.to_csv(index=False).encode('utf-8-sig')
            st.download_button(
                label="📥 Scarica Report Supplenze (CSV)",
                data=csv_report,
                file_name="report_supplenze.csv",
                mime="text/csv"
            )
        with col_act2:
            if st.button("🗑️ Svuota Registro"):
                st.session_state.assignments = []
                st.rerun()
