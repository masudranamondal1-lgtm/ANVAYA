import streamlit as st
import pandas as pd
import json
from database import db
from utils import i18n

def render_taxonomy_manager():
    st.header(i18n.tr('Taxonomy Manager'))
    st.write("Manage your reusable Entity Categories, Subcategories, and Relationship Types.")

    with db.get_connection() as conn:
        profiles = db.get_profiles(conn)
    
    if not profiles:
        st.error(i18n.tr('No taxonomy profiles found. Please restart the app to reset.'))
        return
        
    profile_options = {p["name"]: p["profile_id"] for p in profiles}
    selected_profile_name = st.selectbox(i18n.tr('Active Taxonomy Profile'), list(profile_options.keys()))
    profile_id = profile_options[selected_profile_name]

    tab_cat, tab_rel, tab_meta, tab_io = st.tabs([
        i18n.tr('📁 Entity Categories'), i18n.tr('🔗 Relationship Types'), i18n.tr('⚙️ Custom Metadata'), i18n.tr('📦 Import / Export')
    ])

    # --- TAB 1: ENTITY CATEGORIES ---
    with tab_cat:
        with db.get_connection() as conn:
            cats = db.get_categories(conn, profile_id)
            
        cat_options = {c["name"]: c["category_id"] for c in cats}
        
        with st.form("add_category"):
            st.subheader(i18n.tr('Add Category / Subcategory'))
            col1, col2, col3 = st.columns(3)
            cat_name = col1.text_input(i18n.tr('Category Name *'))
            parent = col2.selectbox(i18n.tr('Parent Category (Optional)'), [None] + list(cat_options.keys()))
            color = col3.color_picker(i18n.tr('Highlight Color'), "#808080")
            cat_desc = st.text_input(i18n.tr('Description'))
            
            if st.form_submit_button(i18n.tr('Add Category')):
                if cat_name.strip():
                    parent_id = cat_options.get(parent) if parent else None
                    with db.get_connection() as conn:
                        db.save_category(conn, profile_id=profile_id, name=cat_name.strip(), description=cat_desc, parent_id=parent_id)
                    st.success(i18n.tr("Category '{cat_name}' added.", cat_name=cat_name))
                    st.rerun()
                    
        st.subheader(i18n.tr('Current Categories'))
        if cats:
            df = pd.DataFrame([dict(c) for c in cats])
            st.dataframe(df[["category_id", "parent_id", "name", "description"]], hide_index=True)

    # --- TAB 2: RELATIONSHIP TYPES ---
    with tab_rel:
        with db.get_connection() as conn:
            rels = db.get_relationship_types(conn, profile_id)
            
        with st.form("add_relationship"):
            st.subheader(i18n.tr('Add Relationship Type'))
            col1, col2 = st.columns(2)
            rel_name = col1.text_input(i18n.tr('Relationship Name *'), placeholder=i18n.tr('e.g. flows_through'))
            group = col2.text_input(i18n.tr('Group'), value="General")
            rel_desc = st.text_input(i18n.tr('Description'))
            directed = st.checkbox(i18n.tr('Is Directed?'), value=True)
            
            if st.form_submit_button(i18n.tr('Add Relationship Type')):
                if rel_name.strip():
                    with db.get_connection() as conn:
                        db.save_relationship_type(conn, profile_id=profile_id, group_name=group, name=rel_name.strip(), description=rel_desc, directed=1 if directed else 0)
                    st.success(i18n.tr("Relationship '{rel_name}' added.", rel_name=rel_name))
                    st.rerun()

        st.subheader(i18n.tr('Current Relationship Types'))
        if rels:
            df = pd.DataFrame([dict(r) for r in rels])
            st.dataframe(df[["type_id", "group_name", "name", "directed", "description"]], hide_index=True)

    # --- TAB 3: CUSTOM METADATA ---
    with tab_meta:
        with db.get_connection() as conn:
            attrs = db.get_attribute_definitions(conn, profile_id)
        
        with st.form("add_attribute"):
            st.subheader(i18n.tr('Add Custom Metadata Field'))
            col1, col2, col3 = st.columns(3)
            target = col1.selectbox(i18n.tr('Applies To'), ["entities", "relationships"])
            attr_name = col2.text_input(i18n.tr('Attribute Name *'), placeholder=i18n.tr('e.g. Basin, Length'))
            data_type = col3.selectbox(i18n.tr('Data Type'), ["text", "integer", "decimal", "date", "boolean", "json"])
            
            if st.form_submit_button(i18n.tr('Add Attribute')):
                if attr_name.strip():
                    with db.get_connection() as conn:
                        db.save_attribute_definition(conn, profile_id=profile_id, target_table=target, category_id=None, name=attr_name.strip(), data_type=data_type, description="")
                    st.success(i18n.tr("Attribute '{attr_name}' added.", attr_name=attr_name))
                    st.rerun()
                    
        st.subheader(i18n.tr('Current Attributes'))
        if attrs:
            df = pd.DataFrame([dict(a) for a in attrs])
            st.dataframe(df[["attribute_id", "target_table", "name", "data_type"]], hide_index=True)

    # --- TAB 4: IMPORT / EXPORT ---
    with tab_io:
        st.subheader(i18n.tr('Export Profile'))
        st.write("Download this taxonomy as a JSON file to share with other researchers or back it up.")
        with db.get_connection() as conn:
            profile_data = db.export_profile(conn, profile_id)
            json_str = json.dumps(profile_data, ensure_ascii=False, indent=2)
            
        st.download_button(
            label=i18n.tr('📥 Download Taxonomy JSON'),
            data=json_str.encode("utf-8"),
            file_name=f"textencode_taxonomy_{profile_id}.json",
            mime="application/json"
        )
        
        st.divider()
        
        st.subheader(i18n.tr('Import Profile'))
        st.write("Upload a previously exported JSON taxonomy. This will create a **new profile** so you don't overwrite your current work.")
        
        uploaded_file = st.file_uploader(i18n.tr('Upload JSON'), type=["json"])
        if uploaded_file is not None:
            try:
                data = json.load(uploaded_file)
                if st.button(i18n.tr('Confirm Import'), type="primary"):
                    with db.get_connection() as conn:
                        new_id = db.import_profile(conn, data)
                    st.success(i18n.tr('Successfully imported taxonomy as a new profile (ID: {new_id}). Please select it from the dropdown above.', new_id=new_id))
                    st.rerun()
            except Exception as e:
                st.error(i18n.tr('Invalid JSON file: {e}', e=e))
