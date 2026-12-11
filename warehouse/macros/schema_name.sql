{# Use the plain schema name, such as "core", rather than dbt's default "main_core". #}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name or target.schema }}
{%- endmacro %}
