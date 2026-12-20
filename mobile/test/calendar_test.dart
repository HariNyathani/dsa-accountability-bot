import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/features/dashboard/data/models/user_stats.dart';

void main() {
  test('monthly activity uses owner calendar and distinct visible dates', () {
    final data = HeatmapData.fromJson({
      'window_end': '2024-03-02',
      'dates': {'2024-02-29': 2, '2024-03-01': 1},
      'rest_dates': ['2024-03-01', '2024-03-02'],
      'active_days': 3,
    });
    expect(data.visibleActiveDays, 2);
    expect(data.activeDays, 3);
    expect(data.windowEnd, DateTime(2024, 3, 2));
  });
}
