from django import template
from apps.web.propertylist_views import available

register = template.Library()

@register.simple_tag
def propertylist_available():
    return available()
