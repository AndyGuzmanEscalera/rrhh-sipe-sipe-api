import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:rrhh_repository/rrhh_repository.dart';
import 'package:rrhh_sipe_sipe/features/attendance/models/attendance_pdf.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('renderiza el informe individual con la plantilla oficial de Flutter', () async {
    final directory = Directory(Platform.environment['RRHH_PDF_PARITY_OUTPUT']!);
    final input = jsonDecode(await File('${directory.path}/entradas.json').readAsString())
        as Map<String, dynamic>;
    final report = AttendanceReport.fromJson(input['report']);
    final shift = WorkShift.fromJson(input['shift']);
    final schedules = (input['schedules'] as List)
        .map((row) => SpecialSchedule.fromJson(row)).toList();
    final bytes = await buildAttendancePdf(report, shift, institutionalSchedules: schedules);
    await File('${directory.path}/individual.pdf').writeAsBytes(bytes);
  });
}
