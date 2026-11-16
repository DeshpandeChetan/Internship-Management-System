from django.shortcuts import redirect
from django.contrib import messages
from .account_status import account_status_message

class UserApprovalMiddleware:
    """Middleware to check if user is approved before accessing pages"""
    
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            status = account_status_message(request.user)
            if status:
                from django.contrib.auth import logout
                logout(request)
                messages.error(request, status)
                return redirect('login')
        response = self.get_response(request)
        return response
