from apps.authentication.permissions import role_required

admin_required = role_required(('admin',))
evaluator_required = role_required(('evaluator', 'admin'))
student_required = role_required(('student',))
